"""Invitation tokens: the owner creates one per invited person; the file keeps only hashes (a leaked file gives no access).

    python -m prm.service.tokens create --file tokens.json --email name@example.com --days 30
    python -m prm.service.tokens revoke --file tokens.json --email name@example.com
    python -m prm.service.tokens list   --file tokens.json

Also here: a small in-memory rate limiter (per token or per address).
"""

from __future__ import annotations

import argparse
import hashlib
import json
import secrets
import time
from collections import defaultdict, deque
from datetime import datetime, timedelta, timezone
from pathlib import Path


def _hash(token: str) -> str:
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


class TokenStore:
    def __init__(self, path: Path | str):
        self.path = Path(path)

    def _read(self) -> dict:
        return json.loads(self.path.read_text(encoding="utf-8")) if self.path.exists() else {}

    def _write(self, data: dict) -> None:
        self.path.write_text(json.dumps(data, indent=1), encoding="utf-8")
        try:
            self.path.chmod(0o600)
        except OSError:
            pass

    def create(self, email: str, days: int, now: datetime | None = None) -> str:
        """Return the token ONCE: only its hash is stored. A new token for the same email replaces the old one."""
        if days <= 0:
            raise ValueError("days must be positive")
        now = now or datetime.now(timezone.utc)
        token = secrets.token_urlsafe(24)
        data = {h: v for h, v in self._read().items() if v["email"] != email}
        data[_hash(token)] = {"email": email, "expires": (now + timedelta(days=days)).isoformat(timespec="seconds")}
        self._write(data)
        return token

    def verify(self, token: str | None, now: datetime | None = None) -> str | None:
        """Email of the owner of a valid, not expired token; None otherwise."""
        if not token:
            return None
        entry = self._read().get(_hash(token))
        if not entry:
            return None
        now = now or datetime.now(timezone.utc)
        return entry["email"] if datetime.fromisoformat(entry["expires"]) > now else None

    def revoke(self, email: str) -> int:
        data = self._read()
        keep = {h: v for h, v in data.items() if v["email"] != email}
        self._write(keep)
        return len(data) - len(keep)

    def list(self) -> list[dict]:
        return [{"email": v["email"], "expires": v["expires"]} for v in self._read().values()]


class RateLimiter:
    """At most ``limit`` calls per key in a sliding window of ``window`` seconds."""

    def __init__(self, limit: int, window: float = 60.0, clock=time.monotonic):
        self.limit, self.window, self.clock = limit, window, clock
        self._calls: dict[str, deque] = defaultdict(deque)

    def allow(self, key: str) -> bool:
        now = self.clock()
        q = self._calls[key]
        while q and now - q[0] >= self.window:
            q.popleft()
        if len(q) >= self.limit:
            return False
        q.append(now)
        return True


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("action", choices=["create", "revoke", "list"])
    ap.add_argument("--file", required=True)
    ap.add_argument("--email")
    ap.add_argument("--days", type=int, default=30)
    a = ap.parse_args(argv)
    store = TokenStore(a.file)
    if a.action == "list":
        for row in store.list():
            print(row["email"], "expires", row["expires"])
        return 0
    if not a.email:
        ap.error("--email is required")
    if a.action == "create":
        print(f"Token for {a.email} (valid {a.days} days). Send it privately; it is not stored and cannot be shown again:\n{store.create(a.email, a.days)}")
    else:
        print(f"Revoked {store.revoke(a.email)} token(s) of {a.email}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
