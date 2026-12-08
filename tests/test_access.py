"""Real-data access by request: signed links and tokens, emails, which data set a token unlocks. No network (fake mailer)."""

import dataclasses
import re
import unittest
from datetime import datetime, timedelta, timezone
from urllib.parse import urlparse

from starlette.testclient import TestClient

from prm.service.access import AccessManager, SmtpMailer
from prm.service.allocate import ServiceContext
from prm.service.api import create_app
from prm.service.demo import make_demo_engine
from prm.service.info import load_info
from test_api import BEGINNER, body

NOW = datetime(2026, 12, 8, 12, 0, tzinfo=timezone.utc)
SECRET = "a-long-random-secret-for-tests-only"
GOOD = {"email": "ada@example.com", "justification": "I am a risk analyst and want to check the method on real prices."}


class FakeMailer:
    def __init__(self, fail=False):
        self.sent, self.fail = [], fail

    def send(self, to, subject, body):
        if self.fail:
            raise OSError("smtp down")
        self.sent.append((to, subject, body))


class Clock:
    def __init__(self):
        self.now = NOW

    def __call__(self):
        return self.now


class Base(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        demo = make_demo_engine()
        cls.demo_ctx = ServiceContext.from_config(demo)
        cls.real_ctx = ServiceContext.from_config(dataclasses.replace(demo, is_demo=False, as_of="2026-12-04"))

    def setUp(self):
        self.mail, self.clock = FakeMailer(), Clock()
        self.access = AccessManager(SECRET, "owner@example.com", "https://site.example", self.mail)
        self.client = self.make()

    def make(self, real=True, access=True, **kw):
        app = create_app(self.demo_ctx, topics=load_info(), access=self.access if access else None,
                         real_ctx=self.real_ctx if real else None, now_fn=self.clock, **kw)
        return TestClient(app)

    def approve_link_from(self, text):
        return re.search(r"https://site\.example(/v1/access/approve\?\S+)", text).group(1)

    def token_from(self, text):
        return re.search(r"prm1\.\S+", text).group(0)

    def full_flow(self):
        self.assertEqual(self.client.post("/v1/access/request", json=GOOD).status_code, 202)
        link = self.approve_link_from(self.mail.sent[-1][2])
        form = dict(p.split("=", 1) for p in urlparse(link).query.split("&"))
        r = self.client.post("/v1/access/approve", content="&".join(f"{k}={v}" for k, v in form.items()),
                             headers={"content-type": "application/x-www-form-urlencoded"})
        self.assertIn("Approved", r.text)
        return self.token_from(self.mail.sent[-1][2]), link


class TestTokens(Base):
    def test_a_token_is_valid_until_its_expiry_and_only_with_the_right_secret(self):
        tok, exp = self.access.make_token("ada@example.com", NOW)
        self.assertEqual(exp, NOW + timedelta(hours=24))
        self.assertEqual(self.access.verify_token(tok, NOW + timedelta(hours=23))[0], "ada@example.com")
        self.assertIsNone(self.access.verify_token(tok, NOW + timedelta(hours=24, seconds=1)))
        other = AccessManager("another-long-random-secret-123", "o@e.com", "https://x", self.mail)
        self.assertIsNone(other.verify_token(tok, NOW))

    def test_tampering_breaks_the_signature(self):
        tok, _ = self.access.make_token("ada@example.com", NOW)
        tag, b, e, sig = tok.split(".")
        self.assertIsNone(self.access.verify_token(f"{tag}.{b}.{int(e) + 86400}.{sig}", NOW))      # longer expiry
        self.assertIsNone(self.access.verify_token(".".join((tag, "bWFsbG9yeUB4Lnk", e, sig)), NOW))  # other email
        for junk in (None, "", "abc", "a.b.c.d", "prm1.!!.1.x"):
            self.assertIsNone(self.access.verify_token(junk, NOW))

    def test_short_secret_is_refused(self):
        with self.assertRaises(ValueError):
            AccessManager("short", "o@e.com", "https://x", self.mail)

    def test_smtp_mailer_needs_host_user_and_password(self):
        self.assertIsNone(SmtpMailer.from_env({"PRM_SMTP_HOST": "h"}))
        m = SmtpMailer.from_env({"PRM_SMTP_HOST": "h", "PRM_SMTP_USER": "u@x", "PRM_SMTP_PASSWORD": "p"})
        self.assertEqual((m.port, m.sender), (587, "u@x"))


class TestRequestAndApproval(Base):
    def test_request_emails_the_owner_with_an_approve_link_and_nothing_goes_to_the_visitor(self):
        r = self.client.post("/v1/access/request", json=GOOD)
        self.assertEqual((r.status_code, r.json()), (202, {"status": "sent"}))
        to, subject, text = self.mail.sent[0]
        self.assertEqual(to, "owner@example.com")
        self.assertIn("ada@example.com", text)
        self.assertIn("risk analyst", text)
        self.assertEqual(len(self.mail.sent), 1)

    def test_bad_requests_send_nothing(self):
        for payload in ({**GOOD, "email": "not-an-email"}, {**GOOD, "email": "a@b.co,evil@x.com"}, {**GOOD, "justification": "too short"},
                        {**GOOD, "justification": "x" * 1001}, {}):
            self.assertEqual(self.client.post("/v1/access/request", json=payload).status_code, 400, payload)
        self.assertEqual(self.make().post("/v1/access/request", content=b"not json").status_code, 400)
        self.assertEqual(self.mail.sent, [])

    def test_the_approve_link_only_shows_a_button_and_sends_nothing(self):
        self.client.post("/v1/access/request", json=GOOD)
        r = self.client.get(self.approve_link_from(self.mail.sent[0][2]))
        self.assertEqual(r.status_code, 200)
        self.assertIn("<button", r.text)
        self.assertEqual(len(self.mail.sent), 1)                      # a mail scanner opening the link approves nobody

    def test_pressing_the_button_emails_a_token_to_the_visitor(self):
        token, _ = self.full_flow()
        self.assertEqual(self.mail.sent[-1][0], "ada@example.com")
        self.assertEqual(self.access.verify_token(token, NOW)[0], "ada@example.com")

    def test_forged_or_expired_links_are_refused(self):
        self.client.post("/v1/access/request", json=GOOD)
        link = self.approve_link_from(self.mail.sent[0][2])
        self.assertIn("not valid", self.client.get(link.replace("ada%40example.com", "eve%40example.com")).text)
        self.assertIn("not valid", self.client.get("/v1/access/approve?e=a%40b.co&x=9999999999&s=abc").text)
        self.clock.now = NOW + timedelta(days=4)
        self.assertIn("not valid", self.client.get(link).text)
        self.assertEqual(len(self.mail.sent), 1)

    def test_the_request_is_rate_limited_per_visitor(self):
        codes = [self.client.post("/v1/access/request", json=GOOD).status_code for _ in range(7)]
        self.assertEqual(codes, [202] * 5 + [429] * 2)

    def test_mail_failure_is_a_clean_error_without_details(self):
        self.mail.fail = True
        r = self.client.post("/v1/access/request", json=GOOD)
        self.assertEqual(r.status_code, 503)
        self.assertNotIn("smtp", r.text.lower())

    def test_without_access_configured_the_endpoints_say_so(self):
        c = self.make(access=False)
        self.assertEqual(c.post("/v1/access/request", json=GOOD).status_code, 503)
        self.assertEqual(c.get("/v1/health").json()["access_requests"], False)


class TestTokenUnlocksRealData(Base):
    def test_demo_without_token_real_with_token(self):
        demo = self.client.post("/v1/allocate", json=body()).json()
        self.assertTrue(demo["is_demo"])
        token, _ = self.full_flow()
        real = self.client.post("/v1/allocate", json=body(), headers={"Authorization": f"Bearer {token}"}).json()
        self.assertFalse(real["is_demo"])
        self.assertEqual(real["data_as_of"], "2026-12-04")

    def test_bad_or_expired_token_is_refused_not_silently_demo(self):
        token, _ = self.full_flow()
        bad = self.client.post("/v1/allocate", json=body(), headers={"Authorization": "Bearer nonsense"})
        self.assertEqual(bad.status_code, 401)
        self.clock.now = NOW + timedelta(hours=25)
        late = self.client.post("/v1/allocate", json=body(), headers={"Authorization": f"Bearer {token}"})
        self.assertEqual(late.status_code, 401)

    def test_valid_token_but_no_real_data_online_says_so(self):
        c = self.make(real=False)
        token = self.access.make_token("ada@example.com", NOW)[0]
        r = c.post("/v1/allocate", json=body(), headers={"Authorization": f"Bearer {token}"})
        self.assertEqual(r.status_code, 503)
        self.assertEqual(c.get("/v1/health").json()["real_data_online"], False)

    def test_verify_endpoint(self):
        token, _ = self.full_flow()
        j = self.client.get("/v1/access/verify", headers={"Authorization": f"Bearer {token}"}).json()
        self.assertEqual((j["valid"], j["real_data_online"]), (True, True))
        self.assertTrue(j["expires_at"].startswith("2026-12-09T12:00"))
        self.assertEqual(self.client.get("/v1/access/verify", headers={"Authorization": "Bearer x"}).status_code, 401)

    def test_universe_follows_the_token_too(self):
        token, _ = self.full_flow()
        self.assertTrue(self.client.get("/v1/universe").json()["is_demo"])
        self.assertFalse(self.client.get("/v1/universe", headers={"Authorization": f"Bearer {token}"}).json()["is_demo"])


if __name__ == "__main__":
    unittest.main()


class TestLiveReal(Base):
    """The server builds the real data itself when a token holder asks (fake runner and loader: no network)."""

    def live(self, fail_times=0, clock=None):
        from prm.service.live import LiveReal
        calls = {"run": 0}

        def runner(folder):
            calls["run"] += 1
            if calls["run"] <= fail_times:
                raise RuntimeError("yahoo down")

        data = dataclasses.replace(make_demo_engine(), is_demo=False, as_of="2026-12-08")
        self.calls = calls
        return LiveReal("unused", runner=runner, loader=lambda folder: (data, {"as_of": "2026-12-08"}), clock=clock or (lambda: 1000.0))

    def app(self, live):
        return TestClient(create_app(self.demo_ctx, topics=load_info(), access=self.access, real_source=live, now_fn=self.clock))

    def token(self):
        return {"Authorization": f"Bearer {self.access.make_token('ada@example.com', NOW)[0]}"}

    def test_verification_builds_the_real_data_once_and_then_the_calculator_uses_them(self):
        c = self.app(self.live())
        before = c.post("/v1/allocate", json=body(), headers=self.token())
        self.assertEqual(before.status_code, 503)                           # nothing built yet
        j = c.get("/v1/access/verify", headers=self.token()).json()
        self.assertEqual((j["real_data"], j["real_data_online"]), ("ready", True))
        self.assertFalse(c.post("/v1/allocate", json=body(), headers=self.token()).json()["is_demo"])
        c.get("/v1/access/verify", headers=self.token())
        self.assertEqual(self.calls["run"], 1)                              # fresh data are not downloaded again

    def test_first_build_failure_is_reported_and_retried_on_the_next_verification(self):
        c = self.app(self.live(fail_times=1))
        j = c.get("/v1/access/verify", headers=self.token()).json()
        self.assertEqual((j["valid"], j["real_data"], j["real_data_online"]), (True, "failed", False))
        self.assertNotIn("yahoo", repr(j).lower())
        self.assertEqual(c.post("/v1/allocate", json=body(), headers=self.token()).status_code, 503)
        self.assertEqual(c.get("/v1/access/verify", headers=self.token()).json()["real_data"], "ready")

    def test_old_data_are_rebuilt_and_a_failed_rebuild_keeps_serving_the_old_data(self):
        t = {"now": 1000.0}
        live = self.live(clock=lambda: t["now"])
        c = self.app(live)
        c.get("/v1/access/verify", headers=self.token())
        t["now"] += 25 * 3600
        live.runner = lambda folder: (_ for _ in ()).throw(RuntimeError("down"))
        j = c.get("/v1/access/verify", headers=self.token()).json()
        self.assertEqual(j["real_data"], "ready")
        self.assertFalse(c.post("/v1/allocate", json=body(), headers=self.token()).json()["is_demo"])

    def test_only_one_build_runs_at_a_time(self):
        import threading
        from prm.service.live import LiveReal
        gate, started, runs = threading.Event(), threading.Event(), []

        def runner(folder):
            runs.append(1)
            started.set()
            gate.wait(5)

        data = dataclasses.replace(make_demo_engine(), is_demo=False)
        live = LiveReal("unused", runner=runner, loader=lambda f: (data, {}), clock=lambda: 1.0)
        results = []
        t1 = threading.Thread(target=lambda: results.append(live.ensure_built()))
        t1.start()
        started.wait(5)
        self.assertEqual(live.status(), "building")
        t2 = threading.Thread(target=lambda: results.append(live.ensure_built()))
        t2.start()
        gate.set()
        t1.join(5), t2.join(5)
        self.assertEqual((len(runs), results), (1, ["ready", "ready"]))

    def test_the_pipeline_runner_stops_at_the_first_failing_stage(self):
        import subprocess
        from unittest import mock
        from prm.service.live import run_pipeline
        done = subprocess.CompletedProcess([], 1, stdout="", stderr="boom")
        with mock.patch("prm.service.live.subprocess.run", return_value=done) as m:
            with self.assertRaises(RuntimeError):
                run_pipeline("out")
        self.assertEqual(m.call_count, 1)
