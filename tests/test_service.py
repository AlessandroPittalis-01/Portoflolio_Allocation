"""Tests for prm.service: questionnaire, answers -> profile, one allocation as a JSON-ready answer. Synthetic data, no network."""

import json
import tempfile
import unittest
from pathlib import Path

from pydantic import ValidationError

from prm.config import load_profiles
from prm.service.allocate import EngineData, ServiceContext, allocate_request, questionnaire_for
from prm.service.errors import ServiceError
from prm.service.mapping import band_rank, map_answers, var_to_vol
from prm.service.questionnaire import describe, load_questionnaire, validate_answers
from prm.service.schemas import AllocateRequest
from test_backtest import make_meta, make_world, write_portfolio

Q = load_questionnaire()
ANCHORS = load_profiles()

BEGINNER = {"horizon_years": 12, "loss_reaction": "buy_more", "needs_money_within_3y": False, "income_stability": "stable", "emergency_fund": "gt6", "objective": "growth"}
EXPERT = {"horizon_years": 15, "var99_1d_tolerance": 0.015, "max_drawdown_tolerance": -0.25, "needs_money_within_3y": False, "income_stability": "stable", "emergency_fund": "gt6", "objective": "growth", "past_loss_experience": "held_calm"}


def req(level="beginner", answers=None, language="en", **kw):
    return AllocateRequest(schema_version="1", level=level, language=language, answers=BEGINNER if answers is None else answers, **kw)


class TestQuestionnaireFile(unittest.TestCase):
    def test_every_text_exists_in_both_languages(self):
        for level in ("beginner", "intermediate", "expert"):
            for lang in ("en", "it"):
                d = describe(Q, level, lang)
                self.assertTrue(d["questions"])
                self.assertTrue(all(item["text"] for item in d["questions"]))
                self.assertIn("didattico" if lang == "it" else "Educational", d["notice"])

    def test_questions_change_with_the_level(self):
        ids = {lv: [x["id"] for x in describe(Q, lv, "en")["questions"]] for lv in ("beginner", "intermediate", "expert")}
        self.assertIn("loss_reaction", ids["beginner"])
        self.assertIn("max_loss", ids["intermediate"])
        self.assertNotIn("max_loss", ids["beginner"])
        self.assertIn("var99_1d_tolerance", ids["expert"])
        self.assertNotIn("var99_1d_tolerance", ids["beginner"] + ids["intermediate"])
        self.assertEqual(len(ids["beginner"]), 6)
        self.assertEqual(len(ids["intermediate"]), 7)
        self.assertEqual(len(ids["expert"]), 10)
        for new in ("past_loss_experience", "income_stability", "emergency_fund", "objective"):
            self.assertIn(new, ids["expert"])
        for gone in ("fx_tolerance", "base_currency"):               # removed: all numbers are in EUR (decision 54)
            self.assertNotIn(gone, ids["expert"])

    def test_broken_file_is_rejected(self):
        bad = Path(tempfile.mkdtemp()) / "q.yaml"
        bad.write_text(Path(__import__("prm.service.questionnaire", fromlist=["x"]).DEFAULT_QUESTIONNAIRE_PATH).read_text(encoding="utf-8")
                       .replace('it: "Tra quanti anni pensi di aver bisogno di questi soldi?"', 'it: ""'), encoding="utf-8")
        with self.assertRaises(ValueError):
            load_questionnaire(bad)


class TestValidation(unittest.TestCase):
    def test_valid_answers_are_returned_clean(self):
        self.assertEqual(validate_answers(Q, "beginner", {**BEGINNER, "horizon_years": 12.0}, "en")["horizon_years"], 12)

    def test_errors_are_in_the_user_language(self):
        with self.assertRaises(ServiceError) as c:
            validate_answers(Q, "beginner", {"horizon_years": 12, "needs_money_within_3y": False}, "it")
        self.assertEqual((c.exception.code, c.exception.field), ("missing_field", "loss_reaction"))
        self.assertIn("mancante", c.exception.message)

    def test_unknown_answer_is_not_ignored(self):
        with self.assertRaises(ServiceError) as c:
            validate_answers(Q, "beginner", {**BEGINNER, "var99_1d_tolerance": 0.02}, "en")
        self.assertEqual(c.exception.code, "unknown_field")

    def test_types_ranges_and_options(self):
        bad = [({"horizon_years": 0}, "range"), ({"horizon_years": True}, "type"), ({"horizon_years": 2.5}, "type"),
               ({"horizon_years": float("nan")}, "type"), ({"loss_reaction": "panic"}, "option"),
               ({"needs_money_within_3y": "no"}, "type")]
        for patch, code in bad:
            with self.subTest(patch=patch), self.assertRaises(ServiceError) as c:
                validate_answers(Q, "beginner", {**BEGINNER, **patch}, "en")
            self.assertEqual(c.exception.code, code)

    def test_nan_is_rejected_for_numbers(self):
        with self.assertRaises(ServiceError) as c:
            validate_answers(Q, "expert", {**EXPERT, "var99_1d_tolerance": float("nan")}, "en")
        self.assertEqual(c.exception.code, "range")

    def test_expert_bounds_are_hard(self):
        with self.assertRaises(ServiceError):
            validate_answers(Q, "expert", {**EXPERT, "var99_1d_tolerance": 0.2}, "en")
        with self.assertRaises(ServiceError):
            validate_answers(Q, "expert", {**EXPERT, "equity_cap": 1.0}, "en")
        with self.assertRaises(ServiceError):
            validate_answers(Q, "expert", {**EXPERT, "max_drawdown_tolerance": 0.2}, "en")

    def test_unknown_language_and_level(self):
        with self.assertRaises(ServiceError):
            validate_answers(Q, "beginner", BEGINNER, "fr")
        with self.assertRaises(ServiceError):
            describe(Q, "guru", "en")


class TestMapping(unittest.TestCase):
    def test_band_rank(self):
        bands = [{"lt": 5, "rank": 0}, {"le": 10, "rank": 1}, {"rank": 2}]
        self.assertEqual([band_rank(x, bands) for x in (1, 4.9, 5, 10, 11)], [0, 0, 1, 1, 2])

    def test_most_prudent_answer_wins(self):
        m = map_answers(Q, "beginner", {"horizon_years": 15, "loss_reaction": "sell", "needs_money_within_3y": False}, ANCHORS)
        self.assertEqual(m.profile.name, "prudent")
        m = map_answers(Q, "beginner", {"horizon_years": 15, "loss_reaction": "buy_more", "needs_money_within_3y": False}, ANCHORS)
        self.assertEqual(m.profile.name, "dynamic")
        m = map_answers(Q, "beginner", {"horizon_years": 6, "loss_reaction": "buy_more", "needs_money_within_3y": False}, ANCHORS)
        self.assertEqual(m.profile.name, "balanced")

    def test_money_needed_soon_forces_prudent(self):
        m = map_answers(Q, "intermediate", {"horizon_years": 30, "max_loss": "minus_30", "needs_money_within_3y": True}, ANCHORS)
        self.assertEqual(m.profile.name, "prudent")
        self.assertTrue(any(code == "why_needs_money" for code, _ in m.why))

    def test_profile_is_the_one_of_the_profiles_file(self):
        m = map_answers(Q, "beginner", BEGINNER, ANCHORS)
        self.assertEqual(m.profile, ANCHORS["dynamic"])

    def test_var_to_vol_is_the_inverse_of_the_gaussian_var(self):
        self.assertAlmostEqual(var_to_vol(0.0147, 0.99), 0.10, places=2)       # same relation as in config/limits.yaml

    def test_expert_vol_comes_from_var_and_drawdown_whichever_is_lower(self):
        m = map_answers(Q, "expert", {**EXPERT, "var99_1d_tolerance": 0.010, "max_drawdown_tolerance": -0.40}, ANCHORS)
        self.assertAlmostEqual(m.profile.target_vol, round(var_to_vol(0.010, 0.99), 4), places=4)      # VaR is binding
        m = map_answers(Q, "expert", {**EXPERT, "var99_1d_tolerance": 0.03, "max_drawdown_tolerance": -0.18}, ANCHORS)
        self.assertAlmostEqual(m.profile.target_vol, 0.10, places=4)                                    # drawdown / 1.8 is binding
        self.assertEqual(m.profile.name, "custom")
        self.assertAlmostEqual(m.profile.dd_alert, -0.108)

    def test_expert_cannot_go_beyond_the_horizon_ceiling_or_the_hard_cap(self):
        m = map_answers(Q, "expert", {**EXPERT, "horizon_years": 4, "var99_1d_tolerance": 0.03, "max_drawdown_tolerance": -0.40,
                                      "equity_cap": 0.80}, ANCHORS)
        self.assertEqual(m.profile.target_vol, ANCHORS["prudent"].target_vol)
        self.assertEqual(m.profile.equity_cap, ANCHORS["prudent"].equity_cap)
        self.assertEqual({c for c, _ in m.warnings}, {"warn_hard_cap", "warn_vol_capped", "warn_equity_capped"})
        m = map_answers(Q, "expert", {**EXPERT, "horizon_years": 30, "var99_1d_tolerance": 0.04, "max_drawdown_tolerance": -0.40}, ANCHORS)
        self.assertLessEqual(m.profile.target_vol, Q.expert["vol_hard_cap"])
        self.assertIn("warn_hard_cap", {c for c, _ in m.warnings})

    def test_expert_target_below_the_fx_floor_is_raised_and_said(self):
        m = map_answers(Q, "expert", {**EXPERT, "var99_1d_tolerance": 0.004, "max_drawdown_tolerance": -0.05}, ANCHORS)
        self.assertEqual(m.profile.target_vol, Q.expert["vol_floor_eur"])      # numbers are in EUR: no exchange-rate noise raises the floor
        self.assertIn("warn_vol_floor", {c for c, _ in m.warnings})


class TestContract(unittest.TestCase):
    def test_request_schema_is_strict(self):
        for bad in ({"schema_version": "2"}, {"level": "guru"}, {"language": "fr"}, {"extra": 1}, {"options": {"method": "magic"}}):
            with self.subTest(bad=bad), self.assertRaises(ValidationError):
                AllocateRequest(**{"schema_version": "1", "level": "beginner", "answers": BEGINNER, **bad})

    def test_options_default_to_risk_budget(self):
        self.assertEqual(req().options.method, "risk_budget")


class TestAllocateRequest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        tmp = Path(tempfile.mkdtemp())
        pln, local = make_world()
        catalog = {"eq_old": {"name": "Equity old", "isin": "IE0000000001"}}
        data = EngineData(pln, local, make_meta(), write_portfolio(tmp / "p.yaml"), as_of="2026-12-04", catalog=catalog)
        cls.ctx = ServiceContext.from_config(data)

    def test_response_is_a_consistent_json_document(self):
        r = allocate_request(self.ctx, req())
        doc = json.loads(r.model_dump_json())
        self.assertAlmostEqual(sum(x["weight"] for x in doc["weights"]), 1.0, places=9)
        self.assertTrue(all(x["weight"] > 0 for x in doc["weights"]))
        self.assertEqual(doc["data_as_of"], "2026-12-04")
        self.assertEqual(doc["profile"]["name"], "dynamic")
        self.assertEqual(doc["disclaimer_id"], "edu-v1")
        self.assertIn("Educational", doc["disclaimer"])
        self.assertEqual(doc["weights"][0]["weight"], max(x["weight"] for x in doc["weights"]))
        self.assertEqual({x["id"] for x in doc["limits"]},
                         {"portfolio_vol", "equity_cap", "max_weight", "class_risk_share", "var99_1d", "max_dd"})
        self.assertIn(doc["overall_status"], ("GREEN", "AMBER", "RED"))

    def test_only_results_leave_the_service(self):
        text = allocate_request(self.ctx, req()).model_dump_json()
        def keys(x):
            if isinstance(x, dict):
                for k, v in x.items():
                    yield k
                    yield from keys(v)
            elif isinstance(x, list):
                for v in x:
                    yield from keys(v)
        names = set(keys(json.loads(text)))
        self.assertFalse(names & {"returns", "close", "prices", "series", "covariance"}, names)      # no market data in any field name
        # no price or return series: every number is a scalar or a dict of scalars
        doc = json.loads(text)
        self.assertLess(len(text), 20000)
        self.assertNotIn("accepted_exception", text)
        self.assertNotIn("decision 45", text)
        self.assertTrue(set(doc["risk"]["risk_shares"]) <= {w["asset_id"] for w in doc["weights"]})

    def test_catalog_names_are_used_when_known(self):
        w = {x.asset_id: x for x in allocate_request(self.ctx, req()).weights}
        if "eq_old" in w:
            self.assertEqual((w["eq_old"].name, w["eq_old"].isin), ("Equity old", "IE0000000001"))
        other = next(x for a, x in w.items() if a != "eq_old")
        self.assertEqual((other.name, other.isin), (other.asset_id, None))

    @unittest.expectedFailure
    def test_profiles_are_ordered_by_risk(self):
        # KNOWN PROBLEM (IPS decision 54): the targets 6.5 / 9 / 12% were calibrated in PLN, where the exchange rate adds
        # 5-6% of volatility. In EUR no profile can reach its target (risk-budget portfolios sit at about 4.5-5.5%), so the
        # realised volatility no longer rises with the profile. Remove this marker when the owner decides the EUR targets.
        out = {}
        for reaction in ("sell", "wait", "buy_more"):
            r = allocate_request(self.ctx, req(answers={"horizon_years": 15, "loss_reaction": reaction, "needs_money_within_3y": False, "income_stability": "stable", "emergency_fund": "gt6", "objective": "growth"}))
            out[reaction] = (r.profile.target_vol, r.risk.vol_model, sum(x.weight for x in r.weights if x.asset_class == "equity"))
        self.assertLess(out["sell"][0], out["wait"][0])
        self.assertLess(out["wait"][0], out["buy_more"][0])
        self.assertLess(out["sell"][1], out["buy_more"][1])
        self.assertLessEqual(out["sell"][2], ANCHORS["prudent"].equity_cap + 0.01)

    def test_equity_cap_of_the_profile_is_respected(self):
        r = allocate_request(self.ctx, req(answers={"horizon_years": 15, "loss_reaction": "sell", "needs_money_within_3y": False, "income_stability": "stable", "emergency_fund": "gt6", "objective": "growth"}))
        equity = sum(x.weight for x in r.weights if x.asset_class == "equity")
        self.assertLessEqual(equity, r.profile.equity_cap + 0.002)          # 0.002: rounding of the shown weights

    def test_expert_request_and_language(self):
        r = allocate_request(self.ctx, req("expert", EXPERT, language="it"))
        self.assertEqual(r.profile.name, "custom")
        self.assertEqual(r.language, "it")
        self.assertTrue(any("VaR" in t for t in r.profile.why))
        self.assertIn("didattico", r.disclaimer)
        self.assertTrue(any("dati passati" in t for t in r.warnings))
        self.assertLessEqual(r.profile.target_vol, Q.expert["vol_hard_cap"])

    def test_methods_can_be_chosen(self):
        a = allocate_request(self.ctx, req(options={"method": "equal_weight"}))
        b = allocate_request(self.ctx, req(options={"method": "risk_budget"}))
        self.assertNotEqual({x.asset_id: x.weight for x in a.weights}, {x.asset_id: x.weight for x in b.weights})

    def test_bad_answers_and_impossible_allocation_raise_service_error(self):
        with self.assertRaises(ServiceError):
            allocate_request(self.ctx, req(answers={**BEGINNER, "horizon_years": 99}))
        short = EngineData(self.ctx.data.pln.tail(100), self.ctx.data.local.tail(100), self.ctx.data.meta, self.ctx.data.spec)
        ctx = ServiceContext(short, self.ctx.questionnaire, self.ctx.anchors, self.ctx.limits)
        with self.assertRaises(ServiceError) as c:
            allocate_request(ctx, req())
        self.assertEqual(c.exception.code, "allocation_failed")

    def test_questionnaire_endpoint_body(self):
        body = questionnaire_for(self.ctx, "expert", "it")
        self.assertEqual(body.level, "expert")
        self.assertTrue(any(q.id == "var99_1d_tolerance" for q in body.questions))


if __name__ == "__main__":
    unittest.main()
