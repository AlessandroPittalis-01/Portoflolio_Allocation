"""Real-data access by request, with no database.

Flow: a visitor sends an email address and a justification -> the author receives an email with an "approve" link ->
the author opens the link and presses one button -> the visitor receives a token by email, valid for 24 hours -> the visitor
types it on the site and the calculator switches to the real data.

Nothing is stored on the server. Both the approve link and the token are *signed* with a secret that only the server
knows (HMAC-SHA256): the server can recognise its own signatures and read the expiry inside them, and nobody can forge one.
Consequences, stated honestly: a token cannot be revoked before it expires (keep it short: 24 hours), and an approve link can
be used again until it expires (3 days), which only re-sends a token to the same address.

Email goes through SMTP (``SmtpMailer``); the password stays in the host's secret store, never in the repository.
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import re
import smtplib
import ssl
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from email.message import EmailMessage
from typing import Protocol

EMAIL_RE = re.compile(r"^[^@\s,;<>\"']{1,64}@[A-Za-z0-9.-]{1,190}\.[A-Za-z]{2,}$")
MIN_JUSTIFICATION, MAX_JUSTIFICATION = 20, 1000


class Mailer(Protocol):
    def send(self, to: str, subject: str, body: str) -> None: ...


@dataclass
class SmtpMailer:
    host: str
    port: int
    user: str
    password: str
    sender: str

    def send(self, to: str, subject: str, body: str) -> None:
        msg = EmailMessage()
        msg["From"], msg["To"], msg["Subject"] = self.sender, to, subject
        msg.set_content(body)
        with smtplib.SMTP(self.host, self.port, timeout=20) as s:
            s.starttls(context=ssl.create_default_context())
            s.login(self.user, self.password)
            s.send_message(msg)

    @classmethod
    def from_env(cls, env) -> "SmtpMailer | None":
        host, user, password = env.get("PRM_SMTP_HOST"), env.get("PRM_SMTP_USER"), env.get("PRM_SMTP_PASSWORD")
        if not (host and user and password):
            return None
        return cls(host, int(env.get("PRM_SMTP_PORT", "587")), user, password, env.get("PRM_SMTP_FROM", user))


def _b64(text: str) -> str:
    return base64.urlsafe_b64encode(text.encode("utf-8")).decode("ascii").rstrip("=")


def _unb64(text: str) -> str:
    return base64.urlsafe_b64decode(text + "=" * (-len(text) % 4)).decode("utf-8")


class AccessManager:
    def __init__(self, secret: str, owner_email: str, public_url: str, mailer: Mailer, *,
                 token_hours: int = 24, approve_days: int = 3):
        if len(secret) < 16:
            raise ValueError("the access secret must have at least 16 characters")
        self._secret = secret.encode("utf-8")
        self.owner_email, self.public_url, self.mailer = owner_email, public_url.rstrip("/"), mailer
        self.token_hours, self.approve_days = token_hours, approve_days

    # --- signatures -------------------------------------------------------------------------------
    def _sig(self, kind: str, email: str, exp: int) -> str:
        return hmac.new(self._secret, f"{kind}|{email}|{exp}".encode("utf-8"), hashlib.sha256).hexdigest()[:40]

    def make_token(self, email: str, now: datetime) -> tuple[str, datetime]:
        exp = now + timedelta(hours=self.token_hours)
        e = int(exp.timestamp())
        return f"prm1.{_b64(email)}.{e}.{self._sig('token', email, e)}", exp

    def verify_token(self, token: str | None, now: datetime) -> tuple[str, datetime] | None:
        """(email, expiry) of a genuine, not expired token; None otherwise."""
        try:
            tag, b, e, sig = (token or "").strip().split(".")
            email, exp = _unb64(b), int(e)
        except (ValueError, UnicodeDecodeError):
            return None
        if tag != "prm1" or not hmac.compare_digest(sig, self._sig("token", email, exp)):
            return None
        when = datetime.fromtimestamp(exp, timezone.utc)
        return (email, when) if when > now else None

    def approve_params(self, email: str, now: datetime) -> dict[str, str]:
        exp = int((now + timedelta(days=self.approve_days)).timestamp())
        return {"e": email, "x": str(exp), "s": self._sig("approve", email, exp)}

    def verify_approval(self, params: dict, now: datetime) -> str | None:
        try:
            email, exp, sig = params["e"], int(params["x"]), params["s"]
        except (KeyError, ValueError):
            return None
        ok = hmac.compare_digest(sig, self._sig("approve", email, exp)) and datetime.fromtimestamp(exp, timezone.utc) > now
        return email if ok and EMAIL_RE.match(email) else None

    # --- the two emails ---------------------------------------------------------------------------
    def send_request(self, email: str, justification: str, language: str, now: datetime) -> None:
        from urllib.parse import urlencode
        link = f"{self.public_url}/v1/access/approve?{urlencode(self.approve_params(email, now))}"
        self.mailer.send(self.owner_email, "Portfolio Risk Manager - real data request",
                         f"Someone asks for 24 hours of access to the real data.\n\nEmail: {email}\nLanguage: {language}\n\n"
                         f"Justification (text written by the visitor, not verified):\n{justification}\n\n"
                         f"To approve, open this link and press the button (valid {self.approve_days} days):\n{link}\n\n"
                         "To refuse, do nothing: no token is created and nothing is sent to the visitor.\n")

    def approve(self, email: str, now: datetime) -> datetime:
        token, exp = self.make_token(email, now)
        until = exp.strftime("%Y-%m-%d %H:%M UTC")
        self.mailer.send(email, "Portfolio Risk Manager - your access token (24 hours)",
                         f"Your request was approved.\n\nToken (valid until {until}):\n\n{token}\n\n"
                         "Open the site, press \"I have a token\", paste it and press Unlock. "
                         "The token is personal: please do not share it.\n\n"
                         f"La tua richiesta è stata approvata. Token (valido fino a {until}):\n\n{token}\n\n"
                         "Apri il sito, premi \"Ho un token\", incollalo e premi Sblocca. Il token è personale.\n")
        return exp
