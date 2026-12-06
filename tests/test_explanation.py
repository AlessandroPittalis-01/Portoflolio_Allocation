"""The new questions (they set limits and explain themselves) and the final explanation at three levels."""

import re
import unittest

from prm.service.allocate import ServiceContext, allocate_request
from prm.service.demo import make_demo_engine
from prm.service.explain import LANGS, LEVELS, load_explanation, placeholders
from prm.service.mapping import map_answers
from prm.service.questionnaire import describe, load_questionnaire
from prm.service.schemas import AllocateRequest, Options
from test_service import ANCHORS, BEGINNER, EXPERT, Q

METHODS = ("risk_budget", "equal_weight", "inverse_vol", "risk_parity", "min_variance", "hrp")
INTERMEDIATE = {"horizon_years": 15, "max_loss": "minus_30", "needs_money_within_3y": False, "income_stability": "stable",
                "emergency_fund": "gt6", "objective": "growth", "past_loss_experience": "held_calm", "fx_tolerance": "medium"}


def req(level, answers, lang="en", **opt):
    return AllocateRequest(schema_version="1", level=level, language=lang, answers=answers, options=Options(**opt))


class TestNewQuestions(unittest.TestCase):
    def test_every_question_explains_which_limit_it_sets_in_both_languages(self):
        for level in ("beginner", "intermediate", "expert"):
            for lang in LANGS:
                for q in describe(Q, level, lang)["questions"]:
                    self.assertGreater(len(q["explain"]), 60, f"{level}/{lang}/{q['id']}")

    def test_expert_gets_the_technical_wording_where_it_exists(self):
        b = {q["id"]: q["explain"] for q in describe(Q, "beginner", "en")["questions"]}
        e = {q["id"]: q["explain"] for q in describe(Q, "expert", "en")["questions"]}
        self.assertNotEqual(b["horizon_years"], e["horizon_years"])
        self.assertIn("rank", e["income_stability"].lower())

    def test_the_most_cautious_new_answer_wins(self):
        for qid, bad in (("past_loss_experience", "never"), ("past_loss_experience", "sold"), ("income_stability", "uncertain"),
                         ("emergency_fund", "lt3"), ("objective", "protect")):
            a = dict(INTERMEDIATE, **{qid: bad})
            self.assertEqual(map_answers(Q, "intermediate", a, ANCHORS).profile.name, "prudent", qid)
        self.assertEqual(map_answers(Q, "intermediate", INTERMEDIATE, ANCHORS).profile.name, "dynamic")

    def test_currency_answer_sets_a_limit_not_a_rank(self):
        for ans, cap in (("low", 0.15), ("medium", 0.30), ("high", 0.45)):
            m = map_answers(Q, "intermediate", dict(INTERMEDIATE, fx_tolerance=ans), ANCHORS)
            self.assertEqual(m.fx_cap, cap)
            self.assertEqual(m.profile.name, "dynamic")                 # the rank is not touched
        self.assertIsNone(map_answers(Q, "beginner", BEGINNER, ANCHORS).fx_cap)


class TestExplanationFile(unittest.TestCase):
    def test_every_step_exists_at_every_level_and_language(self):
        raw = load_explanation()
        self.assertEqual([s["id"] for s in raw["steps"]], ["answers", "universe", "risk_estimate", "method", "scaling", "limits", "best", "weak"])
        for s in raw["steps"]:
            for lvl in LEVELS:
                for lang in LANGS:
                    self.assertTrue(s["body"][lvl][lang])

    def test_the_best_step_states_the_criterion_and_denies_a_universal_best(self):
        best = next(s for s in load_explanation()["steps"] if s["id"] == "best")
        for lvl in LEVELS:
            en = " ".join(best["body"][lvl]["en"]).lower()
            self.assertIn("no portfolio that is best for everyone", en) if lvl == "beginner" else None
            self.assertIn("criterion", en)
            self.assertNotIn("guarantee", en.replace("none that is sure", ""))
        self.assertIn("mu", " ".join(best["body"]["expert"]["en"]))


class TestExplanationInTheAnswer(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.ctx = ServiceContext.from_config(make_demo_engine())

    def test_every_method_level_and_language_renders_without_leftovers(self):
        for method in METHODS:
            for level in LEVELS:
                for lang in LANGS:
                    r = allocate_request(self.ctx, req("beginner", BEGINNER, lang, method=method, explain_level=level))
                    ex = r.explanation
                    self.assertEqual(ex.level, level)
                    self.assertEqual(len(ex.steps), 8)
                    text = " ".join(" ".join(s.body) for s in ex.steps)
                    self.assertNotRegex(text, r"\{[a-z_]+\}", f"{method}/{level}/{lang}")
                    self.assertNotIn("{{", text)

    def test_the_default_level_is_the_level_of_the_questionnaire(self):
        for lv, ans in (("beginner", BEGINNER), ("intermediate", INTERMEDIATE), ("expert", EXPERT)):
            self.assertEqual(allocate_request(self.ctx, req(lv, ans)).explanation.level, lv)

    def test_a_higher_level_gives_more_detail_but_the_same_numbers(self):
        a = {lv: allocate_request(self.ctx, req("beginner", BEGINNER, explain_level=lv)) for lv in LEVELS}
        size = {lv: sum(len(p) for s in a[lv].explanation.steps for p in s.body) for lv in LEVELS}
        self.assertLess(size["beginner"], size["intermediate"])
        self.assertLess(size["intermediate"], size["expert"])
        self.assertEqual(a["beginner"].weights, a["expert"].weights)
        self.assertEqual(a["beginner"].risk, a["expert"].risk)

    def test_the_explanation_quotes_the_numbers_of_the_result(self):
        r = allocate_request(self.ctx, req("beginner", BEGINNER, explain_level="expert"))
        text = " ".join(" ".join(s.body) for s in r.explanation.steps)
        self.assertIn(f"{r.profile.target_vol * 100:.1f}%", text)
        self.assertIn(f"{r.risk.var99_1d * 100:.2f}%", text)
        self.assertIn("sigma_p", text)
        self.assertIn("argmin", text)

    def test_italian_explanation_is_in_italian(self):
        r = allocate_request(self.ctx, req("beginner", BEGINNER, "it"))
        self.assertIn("Dalle tue risposte", r.explanation.steps[0].title)
        self.assertIn("Come è stato costruito", r.explanation.title)

    def test_the_currency_limit_chosen_by_the_user_is_used_and_flagged(self):
        r = allocate_request(self.ctx, req("intermediate", dict(INTERMEDIATE, fx_tolerance="low")))
        self.assertEqual(r.profile.fx_cap, 0.15)
        row = next(x for x in r.limits if x.id == "fx_share")
        self.assertEqual(row.upper, 0.15)
        if r.risk.fx_share > 0.15:
            self.assertEqual(row.status, "RED")
            self.assertTrue(any("not forced" in w for w in r.warnings))
        high = allocate_request(self.ctx, req("intermediate", dict(INTERMEDIATE, fx_tolerance="high")))
        self.assertEqual(next(x for x in high.limits if x.id == "fx_share").upper, 0.45)

    def test_placeholders_used_by_the_texts_are_all_supplied(self):
        """If a placeholder were missing, str.format would raise: the loop above proves it; here the list is pinned."""
        self.assertEqual(placeholders(load_explanation()) - {"m_idea", "m_formula", "m_detail", "target_note"},
                         {"dd_alert", "dd_review", "equity_cap", "equity_w", "es", "fx", "fx_cap", "k", "max_dd", "max_weight", "method",
                          "n_assets", "overall", "profile", "target_vol", "top_weight", "var", "vol"})


if __name__ == "__main__":
    unittest.main()
