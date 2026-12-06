"""Start the site.

    python -m prm.service.serve                          demo data, open access (local use, feedback on the interface)
    PRM_SNAPSHOT=snapshot python -m prm.service.serve    real snapshot (stage 16)

Environment: PRM_SNAPSHOT (folder), PRM_TOKENS (token file: access only with a token), PRM_CONTACT_EMAIL (shown on the
access page), PRM_BEHIND_PROXY (1 = trust the X-Forwarded-For header of the host's front end, needed on Cloud Run so that
the rate limit counts each visitor, not the proxy), PRM_MAX_AGE_DAYS (default 10: older data pause the calculator), PRM_HOST (default 127.0.0.1), PORT (default 8000).
"""

from __future__ import annotations

import logging
import os

from prm.service.allocate import ServiceContext
from prm.service.api import create_app
from prm.service.demo import make_demo_engine
from prm.service.info import load_info
from prm.service.snapshot import load_snapshot
from prm.service.tokens import TokenStore


def build_from_env(env=os.environ):
    snapshot = env.get("PRM_SNAPSHOT")
    manifest = None
    if snapshot:
        data, manifest = load_snapshot(snapshot)
    else:
        data = make_demo_engine()
    tokens_file = env.get("PRM_TOKENS")
    tokens = TokenStore(tokens_file) if tokens_file else None
    if snapshot and tokens is None and env.get("PRM_ALLOW_OPEN") != "1":
        raise SystemExit("Real data without PRM_TOKENS: the site would be open to everyone. Create tokens "
                         "(python -m prm.service.tokens create ...) or set PRM_ALLOW_OPEN=1 for a private local test.")
    return create_app(ServiceContext.from_config(data), topics=load_info(), tokens=tokens, require_token=tokens is not None,
                      manifest=manifest, max_age_days=float(env.get("PRM_MAX_AGE_DAYS", "10")) if manifest else None,
                      contact_email=env.get("PRM_CONTACT_EMAIL"))


def main() -> None:
    import uvicorn
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(name)s %(message)s")
    behind = os.environ.get("PRM_BEHIND_PROXY") == "1"
    uvicorn.run(build_from_env(), host=os.environ.get("PRM_HOST", "127.0.0.1"), port=int(os.environ.get("PORT", "8000")),
                proxy_headers=behind, forwarded_allow_ips="*" if behind else None)


if __name__ == "__main__":
    main()
