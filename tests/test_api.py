"""Tests of the HTTP layer and of the flows the web page performs. Synthetic demo data, no network, no browser."""

import re
import json
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path

from starlette.testclient import TestClient

from prm.service.allocate import ServiceContext
from prm.service.api import create_app
from prm.service.demo import make_demo_engine
from prm.service.info import LIMIT_TOPIC, info_for, load_info
from prm.service.tokens import TokenStore

TOPICS = load_info()
BEGINNER = {"horizon_years": 12, "loss_reaction": "wait", "needs_money_within_3y": False, "income_stability": "stable", "emergency_fund": "gt6", "objective": "growth"}


def body(level="beginner", answers=None, language="en", **extra):
    return {"schema_version": "1", "level": level, "language": language, "answers": BEGINNER if answers is None else answers, **extra}


class Base(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.ctx = ServiceContext.from_config(make_demo_engine())

    def client(self, **kw):
        return TestClient(create_app(self.ctx, topics=TOPICS, **kw))


class TestEndpoints(Base):
    def test_health(self):
        r = self.client(contact_email="a@b.c").get("/v1/health")
        self.assertEqual(r.status_code, 200)
        j = r.json()
        self.assertEqual((j["status"], j["is_demo"], j["requires_token"], j["contact_email"]), ("ok", True, False, "a@b.c"))
        self.assertEqual(j["languages"], ["en", "it"])

    def test_questionnaire_every_level_and_language(self):
        c = self.client()
        for level in ("beginner", "intermediate", "expert"):
            for lang in ("en", "it"):
                r = c.get("/v1/questionnaire", params={"level": level, "language": lang})
                self.assertEqual(r.status_code, 200)
                self.assertEqual(r.json()["level"], level)
                self.assertTrue(all(q["text"] for q in r.json()["questions"]))
        self.assertEqual(c.get("/v1/questionnaire", params={"level": "guru"}).status_code, 400)
        self.assertEqual(c.get("/v1/questionnaire", params={"language": "fr"}).status_code, 400)

    def test_info_both_languages(self):
        c = self.client()
        for lang in ("en", "it"):
            j = c.get("/v1/info", params={"language": lang}).json()
            self.assertEqual(j["language"], lang)
            self.assertEqual(set(j["topics"]), set(TOPICS))
        self.assertEqual(c.get("/v1/info", params={"language": "xx"}).status_code, 400)

    def test_responses_are_not_cached_and_have_security_headers(self):
        r = self.client().get("/v1/health")
        self.assertEqual(r.headers["cache-control"], "no-store")
        self.assertEqual(r.headers["x-content-type-options"], "nosniff")
        self.assertIn("default-src 'self'", r.headers["content-security-policy"])

    def test_page_and_static_files_are_served(self):
        c = self.client()
        page = c.get("/")
        self.assertEqual(page.status_code, 200)
        self.assertIn("text/html", page.headers["content-type"])
        for path in ("/static/app.js", "/static/logic.js", "/static/i18n.js", "/static/style.css"):
            self.assertEqual(c.get(path).status_code, 200, path)
            self.assertIn(path, page.text.replace("/static/style.css", path) if path.endswith("css") else page.text)
        self.assertEqual(c.get("/static/../config/limits.yaml").status_code, 404)
        self.assertEqual(c.get("/nope").status_code, 404)

    def test_page_has_no_inline_script_or_style(self):
        html = self.client().get("/").text
        self.assertNotIn("<style", html)
        self.assertNotIn("onclick", html)
        self.assertEqual(html.count("<script"), html.count("<script src="))


class TestAllocateEndpoint(Base):
    def test_ok(self):
        r = self.client().post("/v1/allocate", json=body())
        self.assertEqual(r.status_code, 200)
        j = r.json()
        self.assertAlmostEqual(sum(w["weight"] for w in j["weights"]), 1.0, places=9)
        self.assertTrue(j["is_demo"])
        self.assertEqual(len(j["how_to"]), 5)
        self.assertTrue(any("DEMO" in w for w in j["warnings"]))

    def test_how_to_uses_the_profile_numbers(self):
        j = self.client().post("/v1/allocate", json=body()).json()
        self.assertIn("5 percentage points", " ".join(j["how_to"]))
        self.assertIn("12%", " ".join(j["how_to"]))

    def test_bad_input_gives_400_with_a_message_in_the_language(self):
        c = self.client()
        cases = [({"schema_version": "9"}, "invalid_request"), ({"level": "guru"}, "invalid_request"), ({"extra": 1}, "invalid_request"),
                 ({"answers": {**BEGINNER, "horizon_years": 99}}, "range"), ({"answers": {"horizon_years": 12}}, "missing_field"),
                 ({"options": {"method": "magic"}}, "invalid_request")]
        for patch, code in cases:
            with self.subTest(patch=patch):
                r = c.post("/v1/allocate", json={**body(), **patch})
                self.assertEqual(r.status_code, 400)
                self.assertEqual(r.json()["error"], code)
                self.assertTrue(r.json()["message"])
        r = c.post("/v1/allocate", json=body(answers={"horizon_years": 12}, language="it"))
        self.assertIn("mancante", r.json()["message"])

    def test_not_json_and_too_large(self):
        c = self.client()
        r = c.post("/v1/allocate", content=b"{not json", headers={"content-type": "application/json"})
        self.assertEqual((r.status_code, r.json()["error"]), (400, "invalid_request"))
        r = c.post("/v1/allocate", content=b"x" * 30_000)
        self.assertEqual(r.status_code, 413)
        self.assertEqual(c.get("/v1/allocate").status_code, 405)

    def test_logs_never_contain_the_answers(self):
        with self.assertLogs("prm.service", level="INFO") as cm:
            self.client().post("/v1/allocate", json=body(answers={**BEGINNER, "horizon_years": 17}))
        text = " ".join(cm.output)
        self.assertIn("profile=", text)
        self.assertNotIn("17", re.sub(r"[0-9a-f]{32}", "", text))       # the random request id may contain any digits
        self.assertNotIn("horizon", text)

    def test_stale_data_pauses_the_calculator(self):
        manifest = {"as_of": "2026-11-01"}
        old = lambda: datetime(2026, 12, 6, tzinfo=timezone.utc)
        c = self.client(manifest=manifest, max_age_days=10, now_fn=old)
        self.assertEqual(c.get("/v1/health").json()["status"], "stale")
        r = c.post("/v1/allocate", json=body())
        self.assertEqual((r.status_code, r.json()["error"]), (503, "stale_data"))
        fresh = self.client(manifest=manifest, max_age_days=60, now_fn=old)
        self.assertEqual(fresh.post("/v1/allocate", json=body()).status_code, 200)


class TestAccess(Base):
    def setUp(self):
        self.store = TokenStore(Path(tempfile.mkdtemp()) / "t.json")
        self.token = self.store.create("student@example.com", 30)

    def test_token_required(self):
        c = self.client(tokens=self.store, require_token=True)
        self.assertTrue(c.get("/v1/health").json()["requires_token"])
        self.assertEqual(c.post("/v1/allocate", json=body()).status_code, 401)
        self.assertEqual(c.post("/v1/allocate", json=body(), headers={"Authorization": "Bearer wrong"}).status_code, 401)
        self.assertEqual(c.post("/v1/allocate", json=body(), headers={"Authorization": self.token}).status_code, 401)   # no "Bearer"
        ok = c.post("/v1/allocate", json=body(), headers={"Authorization": f"Bearer {self.token}"})
        self.assertEqual(ok.status_code, 200)

    def test_questions_and_info_stay_open_but_results_do_not(self):
        c = self.client(tokens=self.store, require_token=True)
        self.assertEqual(c.get("/v1/questionnaire").status_code, 200)
        self.assertEqual(c.get("/v1/info").status_code, 200)
        self.assertEqual(c.post("/v1/allocate", json=body()).status_code, 401)

    def test_expired_and_revoked_tokens(self):
        past = lambda: datetime.now(timezone.utc) + timedelta(days=31)
        c = self.client(tokens=self.store, require_token=True, now_fn=past)
        self.assertEqual(c.post("/v1/allocate", json=body(), headers={"Authorization": f"Bearer {self.token}"}).status_code, 401)
        self.store.revoke("student@example.com")
        c = self.client(tokens=self.store, require_token=True)
        self.assertEqual(c.post("/v1/allocate", json=body(), headers={"Authorization": f"Bearer {self.token}"}).status_code, 401)

    def test_401_message_is_in_the_requested_language(self):
        c = self.client(tokens=self.store, require_token=True)
        r = c.post("/v1/allocate?language=it", json=body())
        self.assertIn("invito", r.json()["message"])

    def test_rate_limit(self):
        c = self.client(rate_per_minute=3)
        codes = [c.post("/v1/allocate", json=body()).status_code for _ in range(5)]
        self.assertEqual(codes, [200, 200, 200, 429, 429])

    def test_require_token_without_store_is_a_configuration_error(self):
        with self.assertRaises(ValueError):
            create_app(self.ctx, topics=TOPICS, require_token=True)


def valid_answers(question):
    """What a person could type for a question, built only from the definition the API sent (as the page does)."""
    if question["type"] == "choice":
        return [o["id"] for o in question["options"]]
    if question["type"] == "boolean":
        return [True, False]
    lo, hi = question["min"], question["max"]
    vals = [lo, hi, (lo + hi) / 2]
    return [int(round(v)) for v in vals] if question["type"] == "integer" else vals


class TestUiFlows(Base):
    """For every level, every option the page can offer must lead to an accepted request and a complete answer."""

    def test_every_option_of_every_question_gives_a_valid_answer(self):
        c = self.client(rate_per_minute=10_000)
        for lang in ("en", "it"):
            for level in ("beginner", "intermediate", "expert"):
                qn = c.get("/v1/questionnaire", params={"level": level, "language": lang}).json()
                base = {q["id"]: valid_answers(q)[-1 if q["type"] == "boolean" else 0] for q in qn["questions"]}
                for q in qn["questions"]:
                    for v in valid_answers(q):
                        with self.subTest(level=level, lang=lang, question=q["id"], value=v):
                            r = c.post("/v1/allocate", json=body(level, {**base, q["id"]: v}, lang))
                            self.assertEqual(r.status_code, 200, r.text)
                            j = r.json()
                            self.assertAlmostEqual(sum(w["weight"] for w in j["weights"]), 1.0, places=9)
                            self.assertEqual(j["language"], lang)
                            self.assertEqual(len(j["limits"]), 6 if j["currency"] == "EUR" else 7)          # the currency limit exists only outside EUR
                            self.assertTrue(j["disclaimer"])

    def test_optional_questions_can_be_left_out(self):
        qn = self.client().get("/v1/questionnaire", params={"level": "expert"}).json()
        optional = [q["id"] for q in qn["questions"] if not q["required"]]
        self.assertEqual(set(optional), {"equity_cap", "max_weight_per_etf", "base_currency", "fx_hedge"})
        answers = {"horizon_years": 15, "var99_1d_tolerance": 0.015, "max_drawdown_tolerance": -0.25, "needs_money_within_3y": False, "income_stability": "stable", "emergency_fund": "gt6", "objective": "growth", "past_loss_experience": "held_calm"}
        self.assertEqual(self.client().post("/v1/allocate", json=body("expert", answers)).status_code, 200)

    def test_every_method_offered_by_the_page_works_and_has_an_info_text(self):
        import re
        js = (Path(__file__).resolve().parents[1] / "src/prm/service/static/app.js").read_text(encoding="utf-8")
        methods = re.search(r"const METHODS = \[(.*?)\]", js).group(1).replace('"', "").replace(" ", "").split(",")
        self.assertEqual(len(methods), 6)
        c = self.client(rate_per_minute=10_000)
        for m in methods:
            with self.subTest(method=m):
                self.assertIn(m, TOPICS)
                r = c.post("/v1/allocate", json=body(options={"method": m}))
                self.assertEqual(r.status_code, 200, r.text)
                self.assertEqual(r.json()["method"], m)

    def test_topics_used_by_the_page_exist(self):
        """Every info button of the result page points to a topic that exists."""
        c = self.client()
        j = c.post("/v1/allocate", json=body()).json()
        used = {j["profile"]["name"], j["method"], "portfolio_vol", "fx_share", "var99_1d", "es99_1d", "max_dd", "target_status",
                "risk_shares", "in_sample", "general_data"}
        used |= {LIMIT_TOPIC.get(x["id"], x["id"]) for x in j["limits"]}
        for level in ("beginner", "intermediate", "expert"):
            qn = c.get("/v1/questionnaire", params={"level": level}).json()
            used |= {q["id"] for q in qn["questions"]} | {f"level_{x['id']}" for x in qn["levels"]}
        self.assertFalse(used - set(TOPICS), used - set(TOPICS))

    def test_results_contain_no_market_data(self):
        j = self.client().post("/v1/allocate", json=body()).json()
        text = json.dumps(j)
        self.assertLess(len(text), 20_000)          # texts only: explanation, limit basis, notes; a price series would be far larger
        def numbers(x):
            if isinstance(x, (int, float)):
                yield x
            elif isinstance(x, dict):
                for v in x.values():
                    yield from numbers(v)
            elif isinstance(x, list):
                for v in x:
                    yield from numbers(v)
        self.assertLess(len(list(numbers(j))), 120)           # a few dozen numbers, no series


if __name__ == "__main__":
    unittest.main()


class TestStaticCaching(unittest.TestCase):
    def test_static_files_are_revalidated_so_a_new_deploy_shows_at_once(self):
        from starlette.testclient import TestClient
        from test_service import Q  # noqa: F401
        from prm.service.allocate import ServiceContext
        from prm.service.api import create_app
        from prm.service.demo import make_demo_engine
        from prm.service.info import load_info
        c = TestClient(create_app(ServiceContext.from_config(make_demo_engine()), topics=load_info()))
        r = c.get("/static/app.js")
        self.assertEqual(r.status_code, 200)
        self.assertEqual(r.headers["cache-control"], "no-cache")
        self.assertIn("Version", c.get("/").text)
