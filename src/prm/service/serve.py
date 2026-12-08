"""Start the site.

    python -m prm.service.serve                          demo data, open access (local use, feedback on the interface)
    PRM_SNAPSHOT=snapshot python -m prm.service.serve    real snapshot (stage 16)

Real data on request: PRM_REAL_SNAPSHOT (folder with the real snapshot, served only to token holders), PRM_ACCESS_SECRET (at least
16 random characters: signs links and tokens), PRM_PUBLIC_URL (address of this site, used in the approve link), PRM_CONTACT_EMAIL (the
author, receives the requests) and the mail account: PRM_SMTP_HOST, PRM_SMTP_PORT (587), PRM_SMTP_USER, PRM_SMTP_PASSWORD, PRM_SMTP_FROM.

PRM_REAL_LIVE=1: no snapshot to prepare; when a token holder arrives the server runs stages 01-03 and 16 itself (needs internet from
the host, about 1-3 minutes the first time, rebuilt after PRM_REAL_MAX_AGE_HOURS=24; PRM_REAL_DIR for the working folder).

Environment: PRM_SNAPSHOT (folder), PRM_TOKENS (token file: access only with a token), PRM_CONTACT_EMAIL (shown on the
access page), PRM_BEHIND_PROXY (1 = trust the X-Forwarded-For header of the host's front end, needed on Cloud Run so that
the rate limit counts each visitor, not the proxy), PRM_MAX_AGE_DAYS (default 10: older data pause the calculator), PRM_HOST (default 127.0.0.1), PORT (default 8000).
"""

from __future__ import annotations

import logging
import os

from prm.service.access import AccessManager, SmtpMailer
from prm.service.allocate import ServiceContext
from prm.service.api import create_app
from prm.service.demo import make_demo_engine
from prm.service.info import load_info
from prm.service.live import LiveReal, StaticReal
from prm.service.snapshot import load_snapshot
from prm.service.tokens import TokenStore


def build_from_env(env=os.environ):
    snapshot, real_snapshot = env.get("PRM_SNAPSHOT"), env.get("PRM_REAL_SNAPSHOT")
    manifest = None
    if snapshot:
        data, manifest = load_snapshot(snapshot)
    else:
        data = make_demo_engine()
    # Demo for everybody + real data only for holders of a token (PRM_REAL_SNAPSHOT), requested through the site.
    real_source = access = None
    if real_snapshot:                                             # a ready snapshot (private folder)
        real_data, real_manifest = load_snapshot(real_snapshot)
        real_source = StaticReal(ServiceContext.from_config(real_data), real_manifest)
    elif env.get("PRM_REAL_LIVE") == "1":                         # the server downloads and prepares the real data itself
        real_source = LiveReal(env.get("PRM_REAL_DIR", "/tmp/prm_real_snapshot"), max_age_hours=float(env.get("PRM_REAL_MAX_AGE_HOURS", "24")))
    mailer, secret, owner = SmtpMailer.from_env(env), env.get("PRM_ACCESS_SECRET"), env.get("PRM_CONTACT_EMAIL")
    if mailer and secret and owner:
        access = AccessManager(secret, owner, env.get("PRM_PUBLIC_URL", "http://127.0.0.1:8000"), mailer)
    tokens_file = env.get("PRM_TOKENS")
    tokens = TokenStore(tokens_file) if tokens_file else None
    if snapshot and tokens is None and env.get("PRM_ALLOW_OPEN") != "1":
        raise SystemExit("Real data without PRM_TOKENS: the site would be open to everyone. Create tokens "
                         "(python -m prm.service.tokens create ...) or set PRM_ALLOW_OPEN=1 for a private local test.")
    return create_app(ServiceContext.from_config(data), topics=load_info(), tokens=tokens, require_token=tokens is not None,
                      manifest=manifest, max_age_days=float(env.get("PRM_MAX_AGE_DAYS", "10")) if manifest else None,
                      contact_email=env.get("PRM_CONTACT_EMAIL"), access=access, real_source=real_source)


def main() -> None:
    import uvicorn
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(name)s %(message)s")
    behind = os.environ.get("PRM_BEHIND_PROXY") == "1"
    uvicorn.run(build_from_env(), host=os.environ.get("PRM_HOST", "127.0.0.1"), port=int(os.environ.get("PORT", "8000")),
                proxy_headers=behind, forwarded_allow_ips="*" if behind else None)


if __name__ == "__main__":
    main()
