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

import html
import json
import logging
from datetime import datetime, timezone
from urllib.parse import parse_qs
from pathlib import Path

from pydantic import ValidationError
from starlette.applications import Starlette
from starlette.concurrency import run_in_threadpool
from starlette.middleware.base import BaseHTTPMiddleware
from starlette.requests import Request
from starlette.responses import FileResponse, HTMLResponse, JSONResponse
from starlette.routing import Mount, Route
from starlette.staticfiles import StaticFiles

from prm.service.access import EMAIL_RE, MAX_JUSTIFICATION, MIN_JUSTIFICATION, AccessManager
from prm.service.backtest import run_backtest
from prm.service.allocate import ServiceContext, allocate_request, questionnaire_for
from prm.service.check import universe
from prm.service.errors import ServiceError
from prm.service.live import StaticReal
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
            if k not in resp.headers:                       # a route may set a stricter or different policy of its own
                resp.headers[k] = v
        if request.url.path.startswith("/v1/"):
            resp.headers["Cache-Control"] = "no-store"
        elif request.url.path.startswith("/static/"):
            resp.headers["Cache-Control"] = "no-cache"          # the browser asks again every time (ETag), so a new deploy shows at once
        return resp


def create_app(ctx: ServiceContext, *, topics: dict, tokens: TokenStore | None = None, require_token: bool = False,
               rate_per_minute: int = 30, manifest: dict | None = None, max_age_days: float | None = None,
               contact_email: str | None = None, access: AccessManager | None = None, real_ctx: ServiceContext | None = None,
               real_manifest: dict | None = None, real_source=None, now_fn=lambda: datetime.now(timezone.utc), static_dir: Path = STATIC_DIR) -> Starlette:
    if require_token and tokens is None:
        raise ValueError("require_token needs a TokenStore")
    q = ctx.questionnaire
    real = real_source or (StaticReal(real_ctx, real_manifest) if real_ctx is not None else None)    # where the real data come from
    limiter = RateLimiter(rate_per_minute)
    bt_limiter = RateLimiter(max(10, rate_per_minute // 3))        # a backtest costs a couple of seconds of CPU
    bt_cache: dict = {}                                            # (data, request) -> result: language switches and re-draws do not recompute
    ask_limiter, ask_all_limiter = RateLimiter(5, 3600.0), RateLimiter(40, 3600.0)       # per visitor / whole site: no mail flood

    def lang_of(value) -> str:
        return value if value in q.languages else "en"

    def fail(status: int, code: str, lang: str, field: str | None = None, **params) -> JSONResponse:
        return JSONResponse({"error": code, "field": field, "message": q.message(f"error_{code}", lang, **params)}, status_code=status)

    def stale(m=None) -> bool:
        m = m if m is not None else manifest
        return bool(m and max_age_days is not None and age_days(m, now_fn()) > max_age_days)

    def bearer(request: Request) -> str | None:
        auth = request.headers.get("authorization", "")
        return auth[7:].strip() if auth.lower().startswith("bearer ") else None

    def resolve(request: Request, lang: str):
        """Which data set and which caller this request is for: (ctx, manifest, who, error response)."""
        tok = bearer(request)
        got = access.verify_token(tok, now_fn()) if (access and tok) else None
        if got:
            if real is None:
                return None, None, None, fail(503, "real_data_unavailable", lang)
            state = real.status()
            if state != "ready":
                return None, None, None, fail(503, "real_data_building" if state == "building" else "real_data_failed", lang)
            use, use_manifest = real.get()
            return use, use_manifest, got[0], None
        if require_token:
            who = tokens.verify(tok, now_fn())
            return (ctx, manifest, who, None) if who else (None, None, None, fail(401, "unauthorized", lang))
        if tok:                                            # a token was sent but is not good: say so, do not silently show the demo
            return None, None, None, fail(401, "unauthorized", lang)
        return ctx, manifest, None, None

    async def health(request: Request):
        return JSONResponse({"status": "stale" if stale() else "ok", "schema_version": SCHEMA_VERSION, "data_as_of": ctx.data.as_of,
                             "is_demo": ctx.data.is_demo, "requires_token": require_token, "contact_email": contact_email,
                             "languages": q.languages, "access_requests": access is not None, "real_data_online": real is not None})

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
        use, _, _, err = resolve(request, lang_of(request.query_params.get("language")))
        if err:
            return err
        return JSONResponse({"etfs": universe(use.data), "is_demo": use.data.is_demo})

    async def solve(request: Request, compute, kind: str):
        lang = lang_of(request.query_params.get("language"))
        raw = await request.body()
        if len(raw) > MAX_BODY:
            return fail(413, "too_large", lang)
        use, use_manifest, who, err = resolve(request, lang)
        if err:
            return err
        key = who or (request.client.host if request.client else "anonymous")
        if not limiter.allow(key) or (kind == "backtest" and not bt_limiter.allow(key)):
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
        if stale(use_manifest):
            return fail(503, "stale_data", lang)
        cache_key = (id(use), req.model_dump_json(exclude={"holdings", "new_cash_pln"})) if kind == "backtest" else None
        hit = bt_cache.get(cache_key) if cache_key else None
        try:
            resp = hit[1] if hit and hit[0] is use else await run_in_threadpool(compute, use, req)
            if cache_key and not (hit and hit[0] is use):
                if len(bt_cache) >= 32:
                    bt_cache.pop(next(iter(bt_cache)))
                bt_cache[cache_key] = (use, resp)
        except ServiceError as exc:
            status = 503 if exc.code == "allocation_failed" else 400
            return JSONResponse(exc.to_dict(), status_code=status)
        if kind == "backtest":
            log.info("backtest level=%s method=%s", req.level, req.options.method)
            return JSONResponse(resp)
        log.info("allocate request_id=%s level=%s profile=%s status=%s", resp.request_id, resp.level, resp.profile.name, resp.overall_status)
        return JSONResponse(resp.model_dump(mode="json"))

    async def allocate(request: Request):
        return await solve(request, allocate_request, "allocate")

    async def backtest(request: Request):
        return await solve(request, run_backtest, "backtest")

    # --- real-data access by request (no database: see prm.service.access) -----------------------------
    def client_ip(request: Request) -> str:
        return request.client.host if request.client else "anonymous"

    async def access_request(request: Request):
        lang = lang_of(request.query_params.get("language"))
        if access is None:
            return fail(503, "access_not_configured", lang)
        raw = await request.body()
        if len(raw) > 4_000:
            return fail(413, "too_large", lang)
        if not (ask_limiter.allow(client_ip(request)) and ask_all_limiter.allow("all")):
            return fail(429, "rate_limited", lang)
        try:
            payload = json.loads(raw or b"{}")
            email = str(payload.get("email", "")).strip()
            why = str(payload.get("justification", "")).strip()
            lang = lang_of(payload.get("language", lang))
        except (json.JSONDecodeError, UnicodeDecodeError, AttributeError):
            return fail(400, "invalid_request", lang, detail="not valid JSON")
        if not EMAIL_RE.match(email):
            return fail(400, "invalid_request", lang, field="email", detail="email: not a valid address")
        if not (MIN_JUSTIFICATION <= len(why) <= MAX_JUSTIFICATION):
            return fail(400, "invalid_request", lang, field="justification",
                        detail=f"justification: between {MIN_JUSTIFICATION} and {MAX_JUSTIFICATION} characters")
        try:
            await run_in_threadpool(access.send_request, email, why, lang, now_fn())
        except Exception:                                  # SMTP down, wrong password...: never show details, never log the text
            log.exception("access request: the email could not be sent")
            return fail(503, "mail_failed", lang)
        log.info("access request sent")
        return JSONResponse({"status": "sent"}, status_code=202)

    def page(title: str, body: str, form: str = "") -> HTMLResponse:
        text = (f"<!doctype html><meta charset=utf-8><meta name=viewport content='width=device-width,initial-scale=1'>"
                f"<title>{html.escape(title)}</title><body style='font-family:system-ui;max-width:34rem;margin:3rem auto;padding:0 1rem'>"
                f"<h1>{html.escape(title)}</h1><p>{html.escape(body)}</p>{form}</body>")
        return HTMLResponse(text, headers={"Content-Security-Policy": "default-src 'none'; style-src 'unsafe-inline'; form-action 'self'; frame-ancestors 'none'",
                                           "Cache-Control": "no-store"})

    async def access_approve(request: Request):
        if access is None:
            return page("Not available", "Requests for real data are not open on this site.")
        if request.method == "POST":
            params = {k: v[0] for k, v in parse_qs((await request.body()).decode("utf-8", "replace")).items()}
        else:
            params = dict(request.query_params)
        email = access.verify_approval(params, now_fn())
        if email is None:
            return page("Link not valid", "This approval link is not valid or has expired.")
        if request.method == "POST":
            try:
                until = await run_in_threadpool(access.approve, email, now_fn())
            except Exception:
                log.exception("access approval: the token email could not be sent")
                return page("Not sent", "The token could not be emailed. Try again in a few minutes.")
            log.info("access approved")
            return page("Approved", f"A token valid until {until.strftime('%Y-%m-%d %H:%M UTC')} was emailed to {email}.")
        hidden = "".join(f"<input type=hidden name='{k}' value='{html.escape(str(params[k]), quote=True)}'>" for k in ("e", "x", "s"))
        form = f"<form method=post action='/v1/access/approve'>{hidden}<button style='font-size:1.1rem;padding:.6rem 1.2rem'>Approve 24 hours</button></form>"
        return page("Approve real-data access?", f"Send a token valid for 24 hours to {email}. If you do nothing, nothing is sent.", form)

    async def access_verify(request: Request):
        """Is the token good? For a good access token this is also the moment the real data are built (it can take minutes)."""
        lang = lang_of(request.query_params.get("language"))
        if not limiter.allow(client_ip(request)):
            return fail(429, "rate_limited", lang)
        tok = bearer(request)
        got = access.verify_token(tok, now_fn()) if (access and tok) else None
        if got:
            state = await run_in_threadpool(real.ensure_built) if real is not None else "off"
            return JSONResponse({"valid": True, "expires_at": got[1].isoformat(timespec="minutes"), "real_data": state,
                                 "real_data_online": state == "ready"})
        if tokens is not None and tokens.verify(tok, now_fn()):
            return JSONResponse({"valid": True, "expires_at": None, "real_data": "off", "real_data_online": False})
        return fail(401, "unauthorized", lang)

    async def index(request: Request):
        return FileResponse(static_dir / "index.html", headers={"Cache-Control": "no-cache"})

    routes = [Route("/v1/health", health), Route("/v1/questionnaire", questionnaire), Route("/v1/info", info),
              Route("/v1/universe", universe_route),
              Route("/v1/access/request", access_request, methods=["POST"]), Route("/v1/access/approve", access_approve, methods=["GET", "POST"]),
              Route("/v1/access/verify", access_verify), Route("/v1/allocate", allocate, methods=["POST"]), Route("/v1/backtest", backtest, methods=["POST"]), Route("/", index), Mount("/static", StaticFiles(directory=static_dir), name="static")]
    app = Starlette(routes=routes)
    app.add_middleware(_Headers)
    return app
