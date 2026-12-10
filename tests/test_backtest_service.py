"""The backtest section of the site: POST /v1/backtest on the synthetic demo market. No network."""

import json
import unittest

from starlette.testclient import TestClient

from prm.service.allocate import ServiceContext
from prm.service.api import create_app
from prm.service.backtest import load_text
from prm.service.demo import make_demo_engine
from prm.service.info import load_info
from test_service import BEGINNER


def body(**kw):
    b = {"schema_version": "1", "level": "beginner", "language": "en", "answers": BEGINNER, "options": {"method": "risk_budget"}}
    b.update(kw)
    return b


class TestBacktestEndpoint(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.c = TestClient(create_app(ServiceContext.from_config(make_demo_engine()), topics=load_info()))
        cls.r = cls.c.post("/v1/backtest", json=body())
        cls.j = cls.r.json()

    def test_ok_and_shape(self):
        self.assertEqual(self.r.status_code, 200, self.r.text)
        n = len(self.j["dates"])
        self.assertGreater(n, 100)
        for k in ("mine", "benchmark", "equal_weight"):
            self.assertEqual(len(self.j["wealth"][k]), n)
            self.assertEqual(len(self.j["drawdown"][k]), n)
            self.assertAlmostEqual(self.j["wealth"][k][0], 100.0, delta=2.0)
        self.assertTrue(all(v <= 1e-9 for v in self.j["drawdown"]["mine"]))              # a drawdown is never positive

    def test_class_shares_add_to_one(self):
        cs = self.j["class_shares"]
        for i in range(len(self.j["class_dates"])):
            self.assertAlmostEqual(sum(cs[c][i] for c in cs), 1.0, places=2)

    def test_all_methods_and_the_benchmark_are_listed_and_the_text_is_honest(self):
        ids = [m["id"] for m in self.j["metrics"]]
        self.assertIn("benchmark_60_40", ids)
        self.assertEqual(len([i for i in ids if i != "benchmark_60_40"]), 6)
        self.assertEqual(len(self.j["why"]), 4)
        text = " ".join(self.j["why"] + self.j["limits"]).lower()
        self.assertNotIn("best", text.replace("the best one in the table", ""))           # the wording never claims the best
        self.assertIn("look-ahead", text)
        self.assertTrue(self.j["demo_note"])                                               # demo data: said on the section itself

    def test_the_answer_carries_no_prices_or_raw_returns(self):
        self.assertNotIn("returns", json.dumps(sorted(self.j)))
        self.assertLessEqual(len(self.j["dates"]), 2000)                                  # weekly points, not daily history

    def test_italian_and_bad_requests(self):
        it = self.c.post("/v1/backtest", json=body(language="it")).json()
        self.assertIn("anni", it["simple"])
        self.assertEqual(self.c.post("/v1/backtest", json=body(answers={})).status_code, 400)
        self.assertEqual(self.c.post("/v1/backtest", content=b"nope").status_code, 400)

    def test_a_repeated_request_is_served_from_the_cache_and_the_limit_is_stricter(self):
        a = self.c.post("/v1/backtest", json=body()).json()
        b2 = self.c.post("/v1/backtest", json=body()).json()
        self.assertEqual(a, b2)
        c = TestClient(create_app(ServiceContext.from_config(make_demo_engine()), topics=load_info(), rate_per_minute=30))
        codes = [c.post("/v1/backtest", json=body(language="it" if i % 2 else "en")).status_code for i in range(12)]
        self.assertEqual(codes[:10], [200] * 10)                   # 30 per minute // 3 = 10 backtests per minute
        self.assertIn(429, codes[10:])

    def test_texts_file_is_complete_in_both_languages(self):
        t = load_text()
        for key in ("title", "intro", "simple", "why_title", "limits_title", "demo_note"):
            self.assertTrue(t[key]["en"] and t[key]["it"], key)
        for k, v in t["why"].items():
            self.assertTrue(v["en"] and v["it"], k)
        for item in t["limits"]:
            self.assertTrue(item["en"] and item["it"])

    def test_every_profile_can_be_replayed(self):
        for ans in ({**BEGINNER, "loss_reaction": "sell"}, {**BEGINNER, "loss_reaction": "buy_more"}):
            r = self.c.post("/v1/backtest", json=body(answers=ans))
            self.assertEqual(r.status_code, 200, r.text)


if __name__ == "__main__":
    unittest.main()
