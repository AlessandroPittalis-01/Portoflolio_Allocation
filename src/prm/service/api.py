"""HTTP layer (Starlette, the base of FastAPI): thin, everything real happens in prm.service.allocate.

    GET  /v1/health         status, data date, whether a token is needed (no secrets)
    GET  /v1/questionnaire  questions of one level in one language
    GET  /v1/info           texts of the info buttons in one language
    POST /v1/allocate       one allocation (token required when the site is invitation only)
    GET  /                  the web page (static files)

Errors are JSON ``{"error", "field", "message"}``: 400 invalid input, 401 no / bad token, 413 too large, 429 rate limit, 503 stale data.
Logs keep time, request id, profile name and status, NEVER the answers.
"""

from __future__ import annotations

import json
import logging
from datetime import datetime, timezone
from pathlib import Path

from pydantic import ValidationError
from starlette.applications import Starlette
from starlette.concurrency import run_in_threadpool
from starlette.middleware.base import BaseHTTPMiddleware
from starlette.requests import Request
from starlette.responses import FileResponse, JSONResponse
from starlette.routing import Mount, Route
from starlette.staticfiles import StaticFiles

from prm.service.allocate import ServiceContext, allocate_request, questionnaire_for
from prm.service.check import universe
from prm.service.errors import ServiceError
from prm.service.info import info_for
from prm.service.schemas import SCHEMA_VERSION, AllocateRequest
from prm.service.snapshot import age_days
from prm.service.tokens import RateLimiter, TokenStore

log = logging.getLogger("prm.service")
STATIC_DIR = Path(__file__).resolve().parent / "static"
MAX_BODY = 20_000
SECURITY_HEADERS = {
    "Content-Security-Policy": "default-src 'self'; img-src 'self' data:; frame-ancestors 'none'; base-uri 'none'; form-action 'none'",
    "X-Content-Type-Options": "nosniff", "Referrer-Policy": "no-referrer", "X-Frame-Options": "DENY",
}


class _Headers(BaseHTTPMiddleware):
    async def dispatch(self, request, call_next):
        resp = await call_next(request)
        for k, v in SECURITY_HEADERS.items():
            resp.headers[k] = v
        if request.url.path.startswith("/v1/"):
            resp.headers["Cache-Control"] = "no-store"
        return resp


def create_app(ctx: ServiceContext, *, topics: dict, tokens: TokenStore | None = None, require_token: bool = False,
               rate_per_minute: int = 30, manifest: dict | None = None, max_age_days: float | None = None,
               contact_email: str | None = None, now_fn=lambda: datetime.now(timezone.utc), static_dir: Path = STATIC_DIR) -> Starlette:
    if require_token and tokens is None:
        raise ValueError("require_token needs a TokenStore")
    q = ctx.questionnaire
    limiter = RateLimiter(rate_per_minute)

    def lang_of(value) -> str:
        return value if value in q.languages else "en"

    def fail(status: int, code: str, lang: str, field: str | None = None, **params) -> JSONResponse:
        return JSONResponse({"error": code, "field": field, "message": q.message(f"error_{code}", lang, **params)}, status_code=status)

    def stale() -> bool:
        return bool(manifest and max_age_days is not None and age_days(manifest, now_fn()) > max_age_days)

    async def health(request: Request):
        return JSONResponse({"status": "stale" if stale() else "ok", "schema_version": SCHEMA_VERSION, "data_as_of": ctx.data.as_of,
                             "is_demo": ctx.data.is_demo, "requires_token": require_token, "contact_email": contact_email,
                             "languages": q.languages})

    async def questionnaire(request: Request):
        try:
            body = questionnaire_for(ctx, request.query_params.get("level", "beginner"), request.query_params.get("language", "en"))
        except ServiceError as exc:
            return JSONResponse(exc.to_dict(), status_code=400)
        return JSONResponse(body.model_dump())

    async def info(request: Request):
        lang = request.query_params.get("language", "en")
        if lang not in q.languages:
            return JSONResponse(ServiceError("invalid_field", f"language must be one of {q.languages}", "language").to_dict(), status_code=400)
        return JSONResponse({"language": lang, "topics": info_for(topics, lang)})

    async def universe_route(request: Request):
        return JSONResponse({"etfs": universe(ctx.data), "is_demo": ctx.data.is_demo})

    async def allocate(request: Request):
        lang = lang_of(request.query_params.get("language"))
        raw = await request.body()
        if len(raw) > MAX_BODY:
            return fail(413, "too_large", lang)
        who = None
        if require_token:
            auth = request.headers.get("authorization", "")
            who = tokens.verify(auth[7:].strip() if auth.lower().startswith("bearer ") else None, now_fn())
            if who is None:
                return fail(401, "unauthorized", lang)
        key = who or (request.client.host if request.client else "anonymous")
        if not limiter.allow(key):
            return fail(429, "rate_limited", lang)
        try:
            payload = json.loads(raw or b"{}")
            if isinstance(payload, dict):
                lang = lang_of(payload.get("language", lang))
            req = AllocateRequest.model_validate(payload)
        except (json.JSONDecodeError, UnicodeDecodeError):
            return fail(400, "invalid_request", lang, detail="not valid JSON")
        except ValidationError as exc:
            first = exc.errors()[0]
            return fail(400, "invalid_request", lang, field=".".join(str(p) for p in first["loc"]) or None,
                        detail=f"{'.'.join(str(p) for p in first['loc'])}: {first['msg']}")
        if stale():
            return fail(503, "stale_data", lang)
        try:
            resp = await run_in_threadpool(allocate_request, ctx, req)
        except ServiceError as exc:
            status = 503 if exc.code == "allocation_failed" else 400
            return JSONResponse(exc.to_dict(), status_code=status)
        log.info("allocate request_id=%s level=%s profile=%s status=%s", resp.request_id, resp.level, resp.profile.name, resp.overall_status)
        return JSONResponse(resp.model_dump(mode="json"))

    async def index(request: Request):
        return FileResponse(static_dir / "index.html", headers={"Cache-Control": "no-cache"})

    routes = [Route("/v1/health", health), Route("/v1/questionnaire", questionnaire), Route("/v1/info", info),
              Route("/v1/universe", universe_route), Route("/v1/allocate", allocate, methods=["POST"]), Route("/", index), Mount("/static", StaticFiles(directory=static_dir), name="static")]
    app = Starlette(routes=routes)
    app.add_middleware(_Headers)
    return app
