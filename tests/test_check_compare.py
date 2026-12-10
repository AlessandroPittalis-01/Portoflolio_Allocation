import unittest
"""Portfolio check and method comparison: API level, synthetic demo data."""

import re
import unittest

from test_api import BEGINNER as BEGINNER_ANSWERS, Base, body


class TestCheckCompare(Base):
    def setUp(self):
        self.c = self.client()
        self.ids = [u["asset_id"] for u in self.c.get("/v1/universe").json()["etfs"]]

    def hold(self, amounts, **extra):
        h = [{"asset_id": a, "amount_pln": v} for a, v in zip(self.ids, amounts)]
        return self.c.post("/v1/allocate", json=body(holdings=h, **extra))

    def test_universe(self):
        j = self.c.get("/v1/universe").json()
        self.assertTrue(j["is_demo"])
        self.assertGreaterEqual(len(j["etfs"]), 5)

    def test_without_holdings_no_check_and_no_comparison_by_default(self):
        j = self.c.post("/v1/allocate", json=body()).json()
        self.assertIsNone(j["check"])
        self.assertIsNone(j["comparison"])

    def test_trades_balance_without_new_money(self):
        j = self.hold([60000, 30000, 10000]).json()["check"]
        self.assertEqual(j["total_pln"], 100000)
        self.assertAlmostEqual(sum(r["trade_pln"] for r in j["rows"]), 0, delta=1)
        self.assertAlmostEqual(sum(r["current_weight"] for r in j["rows"]), 1, places=6)
        self.assertAlmostEqual(sum(r["target_weight"] for r in j["rows"]), 1, places=6)

    def test_buy_only_never_sells_and_stays_within_new_money(self):
        j = self.hold([60000, 30000, 10000], new_cash_pln=5000).json()["check"]
        buys = [r["buy_only_pln"] for r in j["rows"]]
        self.assertTrue(all(b >= 0 for b in buys))
        self.assertLessEqual(sum(buys), 5000 + 1e-6)

    def test_already_on_target_means_hold(self):
        first = self.hold([60000, 30000, 10000]).json()["check"]
        amounts = {r["asset_id"]: r["target_weight"] * 100000 for r in first["rows"]}
        h = [{"asset_id": a, "amount_pln": v} for a, v in amounts.items() if v > 1]
        j = self.c.post("/v1/allocate", json=body(holdings=h)).json()["check"]
        self.assertFalse(j["needs_rebalance"])
        self.assertTrue(all(r["action"] == "hold" for r in j["rows"]))

    def test_comparison_has_yours_model_and_six_methods(self):
        j = self.hold([60000, 30000, 10000], options={"compare": True}).json()["comparison"]
        ids = [r["id"] for r in j["rows"]]
        self.assertEqual(len(ids), 7)
        self.assertEqual(sum(r["is_model"] for r in j["rows"]), 1)
        self.assertEqual(sum(r["is_yours"] for r in j["rows"]), 1)
        self.assertEqual(len(j["methods"]), 6)
        for r in j["rows"]:
            if r["distinguishable"]:
                self.assertGreater(abs(r["cagr_gap_vs_model"]), r["gap_noise"])

    def test_comparison_without_holdings_has_six_methods_only(self):
        j = self.c.post("/v1/allocate", json=body(options={"compare": True})).json()["comparison"]
        self.assertEqual(len(j["rows"]), 6)
        self.assertEqual(sum(r["is_yours"] for r in j["rows"]), 0)

    def test_italian_texts_have_no_leftover_placeholders(self):
        for lang in ("en", "it"):
            j = self.hold([60000, 30000, 10000], new_cash_pln=1000, language=lang, options={"compare": True}).json()
            text = repr(j["check"]["steps"]) + repr(j["comparison"]["reading"]) + repr(j["comparison"]["methods"])
            self.assertIsNone(re.search(r"\{[a-z_0-9]+\}", re.sub(r"\$[^$]*\$", "", text)), text[:200])   # LaTeX between $ has its own braces

    def test_bad_holdings_are_400(self):
        a = self.ids[0]
        for h in ([{"asset_id": "NOPE", "amount_pln": 1}], [{"asset_id": a, "amount_pln": 1}, {"asset_id": a, "amount_pln": 2}],
                  [{"asset_id": a, "amount_pln": -5}], [{"asset_id": a, "amount_pln": 0}]):
            r = self.c.post("/v1/allocate", json=body(holdings=h))
            self.assertEqual(r.status_code, 400, h)
            self.assertTrue(r.json()["field"].startswith("holdings"))


if __name__ == "__main__":
    unittest.main()


class TestYourNotes(Base):
    def test_notes_about_your_portfolio_do_not_claim_a_cap_was_applied(self):
        c = self.client()
        ids = [u["asset_id"] for u in c.get("/v1/universe").json()["etfs"]]
        h = [{"asset_id": ids[0], "amount_pln": 60000}, {"asset_id": ids[1], "amount_pln": 40000}]
        for lang in ("en", "it"):
            j = c.post("/v1/allocate", json=body(holdings=h, language=lang)).json()["check"]
            notes = {x["id"]: x["note"] for x in j["limits"] if x["note"]}
            self.assertIn("max_weight", notes)
            self.assertNotIn("should not happen", notes["max_weight"])
            self.assertNotIn("non dovrebbe succedere", notes["max_weight"])


class TestBuyLines(Base):
    def test_buy_lines_start_on_their_own_line(self):
        c = self.client()
        ids = [u["asset_id"] for u in c.get("/v1/universe").json()["etfs"]]
        h = [{"asset_id": ids[0], "amount_pln": 60000}, {"asset_id": ids[1], "amount_pln": 40000}]
        j = c.post("/v1/allocate", json=body(holdings=h, new_cash_pln=1000)).json()["check"]
        cash = [s for s in j["steps"] if s["id"] == "cashflow"][0]["body"][0]
        self.assertIn(":\n", cash)


class TestCurrency(Base):
    def run_with(self, ccy, **kw):
        opts = {"options": {"currency": ccy.upper()}}               # no question asks for the currency any more: the site uses EUR
        return self.client().post("/v1/allocate", json=body(answers=BEGINNER_ANSWERS, **opts, **kw)).json()

    def test_the_default_is_eur_without_any_currency_option_or_question(self):
        j = self.client().post("/v1/allocate", json=body(answers=BEGINNER_ANSWERS)).json()
        self.assertEqual(j["currency"], "EUR")
        self.assertEqual(j["risk"]["fx_share"], 0.0)
        self.assertEqual(len(j["limits"]), 6)

    def test_eur_has_no_currency_share_and_no_fx_limit(self):
        j = self.run_with("eur")
        self.assertEqual(j["currency"], "EUR")
        self.assertEqual(j["risk"]["fx_share"], 0.0)
        self.assertNotIn("fx_share", [x["id"] for x in j["limits"]])
        self.assertIsNone(j["profile"]["fx_cap"])
        self.assertFalse(any("EUR/PLN" in w and "limit" in w.lower() for w in j["warnings"]))

    def test_pln_keeps_currency_share_and_limit(self):
        j = self.run_with("pln")
        self.assertEqual(j["currency"], "PLN")
        self.assertGreater(j["risk"]["fx_share"], 0.2)
        self.assertIn("fx_share", [x["id"] for x in j["limits"]])

    def test_eur_volatility_is_lower_or_equal_for_the_same_weights_and_texts_are_in_eur(self):
        pln, eur = self.run_with("pln"), self.run_with("eur")
        self.assertLessEqual(eur["risk"]["vol_model"], pln["risk"]["vol_model"] + 1e-9)
        text = repr(eur["explanation"]) + repr(eur["warnings"])
        self.assertNotIn("counted in PLN", text)

    def test_check_amounts_use_the_chosen_currency(self):
        ids = [u["asset_id"] for u in self.client().get("/v1/universe").json()["etfs"]]
        h = [{"asset_id": ids[0], "amount_pln": 60000}, {"asset_id": ids[1], "amount_pln": 40000}]
        j = self.run_with("eur", holdings=h, new_cash_pln=1000)["check"]
        self.assertEqual(j["currency"], "EUR")
        self.assertIn("EUR", repr(j["steps"]))
        self.assertNotIn("PLN", repr(j["steps"]))

    def test_usd_counts_the_dollar_exchange_rate_and_texts_say_usd(self):
        j = self.run_with("usd")
        self.assertEqual(j["currency"], "USD")
        self.assertGreater(j["risk"]["fx_share"], 0.05)
        self.assertIn("fx_share", [x["id"] for x in j["limits"]])
        self.assertIn("EUR/USD", repr(j["limits"]))
        text = repr(j["explanation"]) + repr(j["warnings"]) + repr(j["profile"]["why"])
        self.assertIn("EUR/USD", text)
        self.assertNotIn("EUR/PLN", text)
        self.assertNotIn("counted in PLN", text)

    def test_usd_check_amounts_are_in_usd(self):
        ids = [u["asset_id"] for u in self.client().get("/v1/universe").json()["etfs"]]
        h = [{"asset_id": ids[0], "amount_pln": 60000}, {"asset_id": ids[1], "amount_pln": 40000}]
        j = self.run_with("usd", holdings=h, new_cash_pln=1000)["check"]
        self.assertEqual(j["currency"], "USD")
        self.assertIn("USD", repr(j["steps"]))
        self.assertNotRegex(repr(j["steps"]), r"\d PLN")        # no amount is written in zloty

    def test_usd_without_a_dollar_series_falls_back_to_pln_with_a_warning(self):
        import dataclasses
        from prm.service.allocate import allocate_request
        ctx = self.ctx if hasattr(self, "ctx") else None
        if ctx is None:
            self.skipTest("no direct context in Base")
        ctx2 = dataclasses.replace(ctx, data=dataclasses.replace(ctx.data, usdpln=None))
        from prm.service.schemas import AllocateRequest
        r = allocate_request(ctx2, AllocateRequest(**body(answers=BEGINNER_ANSWERS, options={"currency": "USD"})))
        self.assertEqual(r.currency, "PLN")
        self.assertTrue(any("USD" in w for w in r.warnings))

    def test_a_volatility_below_the_band_is_amber_not_red(self):
        j = self.run_with("pln")
        row = next(x for x in j["limits"] if x["id"] == "portfolio_vol")
        if row["value"] < row["lower"]:
            self.assertEqual(row["status"], "AMBER")


class TestUsdReturns(unittest.TestCase):
    def test_dollar_view_is_the_pln_return_divided_by_the_pln_price_of_the_dollar(self):
        import pandas as pd
        from prm.service.allocate import usd_returns
        idx = pd.bdate_range("2024-01-01", periods=3)
        pln = pd.DataFrame({"a": [0.02, -0.01, 0.0]}, index=idx)
        usd = pd.Series([0.01, 0.0, float("nan")], index=idx)
        out = usd_returns(pln, usd)
        self.assertAlmostEqual(out["a"].iloc[0], 1.02 / 1.01 - 1)
        self.assertAlmostEqual(out["a"].iloc[1], -0.01)
        self.assertEqual(len(out), 2)                     # the day without a dollar rate is dropped, not filled


class TestEurAvailability(Base):
    def test_unselected_usd_candidates_do_not_block_eur_but_a_usd_etf_in_the_data_does(self):
        import copy
        from prm.service.allocate import _all_quoted_in_eur
        from prm.service.demo import make_demo_engine
        data = make_demo_engine()
        self.assertTrue(_all_quoted_in_eur(data))
        data.meta.loc["extra_candidate_usd"] = data.meta.iloc[0]                  # a candidate without returns: ignored
        data.meta.loc["extra_candidate_usd", "currency"] = "USD"
        self.assertTrue(_all_quoted_in_eur(data))
        data.meta.loc[data.pln.columns[0], "currency"] = "USD"                    # an ETF with returns quoted in USD: no EUR view
        self.assertFalse(_all_quoted_in_eur(data))
        data.meta.loc[data.pln.columns[0], "currency"] = ""
        self.assertFalse(_all_quoted_in_eur(data))


class TestEurTargetsAreReachable(Base):
    """IPS decisions 56-57: in EUR every anchor profile reaches its own target, with more equity as the target rises."""

    ANSWERS = {"horizon_years": 15, "needs_money_within_3y": False, "income_stability": "stable", "emergency_fund": "gt6", "objective": "growth"}

    def run_profile(self, reaction):
        return self.client().post("/v1/allocate", json=body(answers={**self.ANSWERS, "loss_reaction": reaction})).json()

    def test_each_profile_reaches_its_target_and_equity_rises_with_it(self):
        out = [self.run_profile(r) for r in ("sell", "wait", "buy_more")]
        for j in out:
            self.assertAlmostEqual(j["risk"]["vol_model"], j["profile"]["target_vol"], delta=0.0015, msg=j["profile"]["name"])
            row = next(x for x in j["limits"] if x["id"] == "portfolio_vol")
            self.assertEqual(row["status"], "GREEN", j["profile"]["name"])
        eq = [sum(w["weight"] for w in j["weights"] if w["asset_class"] == "equity") for j in out]
        self.assertLess(eq[0], eq[1])
        self.assertLess(eq[1], eq[2])
        self.assertEqual([j["profile"]["target_vol"] for j in out], [0.05, 0.075, 0.10])

    def test_raised_equity_budget_is_explained_and_is_the_planned_one_for_the_class_limit(self):
        j = self.run_profile("buy_more")
        self.assertTrue(any("risk budget was raised" in w for w in j["profile"]["why"]))
        self.assertEqual(next(x for x in j["limits"] if x["id"] == "class_risk_share")["status"], "GREEN")
        low = self.run_profile("sell")
        self.assertFalse(any("risk budget was raised" in w for w in low["profile"]["why"]))      # the planned budget already got there


from prm.service.allocate import ServiceContext  # noqa: E402


class TestSolveEquityBudget(unittest.TestCase):
    def setUp(self):
        from prm.service.demo import make_demo_engine
        self.d = make_demo_engine()
        self.ctx = ServiceContext.from_config(self.d)

    def solve(self, profile):
        from prm.allocation.build import solve_equity_budget
        d = self.d
        return solve_equity_budget(d.local, d.local, d.meta, d.spec, profile, d.spec.covariance)

    def test_planned_when_the_target_is_already_reached(self):
        spec, e, status = self.solve(self.ctx.anchors["prudent"])
        self.assertEqual((status, e), ("planned", self.d.spec.class_budgets["equity"]))

    def test_solved_raises_equity_and_keeps_the_bond_to_gold_proportion(self):
        spec, e, status = self.solve(self.ctx.anchors["dynamic"])
        self.assertEqual(status, "solved")
        self.assertGreater(e, self.d.spec.class_budgets["equity"])
        b = spec.class_budgets
        self.assertAlmostEqual(sum(b.values()), 1.0)
        self.assertAlmostEqual(b["bond"] / b["real"], self.d.spec.class_budgets["bond"] / self.d.spec.class_budgets["real"])

    def test_unreachable_target_is_reported_not_forced(self):
        import dataclasses
        p = dataclasses.replace(self.ctx.anchors["dynamic"], target_vol=0.14)
        self.assertEqual(self.solve(p)[2], "unreachable")
