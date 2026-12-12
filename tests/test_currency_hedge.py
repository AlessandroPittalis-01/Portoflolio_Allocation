"""Currency answers (decision 60): base_currency and fx_hedge, both optional, on the synthetic demo market."""

import unittest

from prm.fx.hedge import hedge_site
from prm.service.allocate import ServiceContext, allocate_request
from prm.service.backtest import run_backtest
from prm.service.demo import make_demo_engine
from test_service import BEGINNER, req


class TestCurrencyAnswers(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.ctx = ServiceContext.from_config(make_demo_engine())

    def run_with(self, lang="en", level="beginner", **extra):
        return allocate_request(self.ctx, req(level, {**BEGINNER, **extra}, lang))

    def test_no_answer_means_eur_and_no_fx(self):
        r = self.run_with()
        self.assertEqual(r.currency, "EUR")
        self.assertEqual(r.risk.fx_share, 0.0)
        self.assertFalse([x for x in r.limits if x.id == "fx_share"])

    def test_pln_and_usd_count_the_exchange_rate(self):
        for ccy in ("pln", "usd"):
            r = self.run_with(base_currency=ccy)
            self.assertEqual(r.currency, ccy.upper())
            self.assertGreater(r.risk.fx_share, 0.05, ccy)
            self.assertTrue([x for x in r.limits if x.id == "fx_share"])

    def test_removing_the_currency_risk_removes_the_fx_share_and_says_it_is_a_model(self):
        for ccy in ("pln", "usd"):
            keep = self.run_with(base_currency=ccy, fx_hedge="keep")
            gone = self.run_with(base_currency=ccy, fx_hedge="remove")
            self.assertLess(abs(gone.risk.fx_share), 0.02)
            self.assertGreater(keep.risk.fx_share, gone.risk.fx_share + 0.05)
            self.assertAlmostEqual(gone.risk.vol_model, gone.profile.target_vol, delta=0.01)       # the target is still met
            self.assertTrue(any("model, not a product" in w for w in gone.warnings))
            self.assertFalse(any("model, not a product" in w for w in keep.warnings))
            self.assertTrue(any("hedged" in x for x in gone.profile.why))

    def test_hedge_answer_with_eur_is_ignored_and_said(self):
        r = self.run_with(base_currency="eur", fx_hedge="remove")
        self.assertEqual(r.currency, "EUR")
        self.assertTrue(any("not used" in w for w in r.warnings))

    def test_hedge_costs_a_little_return(self):
        cfg = hedge_site()
        self.assertGreater(cfg["cost_annual"], 0)
        self.assertEqual(cfg["carry_annual"], 0.0)                                          # cautious: carry is not credited
        for k in ("equity", "bond", "real"):
            self.assertEqual(cfg["ratios"][k], 1.0)

    def test_italian_texts_and_expert_level(self):
        r = self.run_with("it", base_currency="pln", fx_hedge="remove")
        self.assertTrue(any("modello, non un prodotto" in w for w in r.warnings))
        e = allocate_request(self.ctx, req("expert", {"horizon_years": 12, "var99_1d_tolerance": 0.02, "max_drawdown_tolerance": -0.2,
                                                       "needs_money_within_3y": False, "income_stability": "stable", "emergency_fund": "gt6",
                                                       "objective": "growth", "past_loss_experience": "held_calm", "base_currency": "pln", "fx_hedge": "remove"}, "en"))
        self.assertEqual(e.currency, "PLN")

    def test_the_backtest_follows_the_currency_answers(self):
        a = run_backtest(self.ctx, req("beginner", {**BEGINNER, "base_currency": "pln", "fx_hedge": "keep"}, "en"))
        b = run_backtest(self.ctx, req("beginner", {**BEGINNER, "base_currency": "pln", "fx_hedge": "remove"}, "en"))
        self.assertEqual(a["currency"], "PLN")
        self.assertNotEqual(a["wealth"]["mine"][-1], b["wealth"]["mine"][-1])


if __name__ == "__main__":
    unittest.main()
