"""The new questions (they set limits and explain themselves) and the final explanation at three levels."""

import re
import unittest
from pathlib import Path

from prm.service.allocate import fx_bound, ServiceContext, allocate_request
from prm.service.demo import make_demo_engine
from prm.service.explain import LANGS, LEVELS, LIMIT_IDS, load_explanation, load_theory, placeholders, theory_placeholders
from prm.service.mapping import map_answers
from prm.service.questionnaire import describe, load_questionnaire
from prm.service.schemas import AllocateRequest, Options
from test_service import ANCHORS, BEGINNER, EXPERT, Q

METHODS = ("risk_budget", "equal_weight", "inverse_vol", "risk_parity", "min_variance", "hrp")
INTERMEDIATE = {"horizon_years": 15, "max_loss": "minus_30", "needs_money_within_3y": False, "income_stability": "stable",
                "emergency_fund": "gt6", "objective": "growth", "past_loss_experience": "held_calm"}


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

    def test_no_answer_sets_a_currency_limit_and_the_default_currency_is_eur(self):
        m = map_answers(Q, "intermediate", INTERMEDIATE, ANCHORS)
        self.assertIsNone(m.fx_cap)
        self.assertEqual(m.currency, "EUR")
        self.assertEqual(m.profile.name, "dynamic")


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
                    self.assertNotRegex(re.sub(r"\$[^$]*\$", "", text), r"\{[a-z_]+\}", f"{method}/{level}/{lang}")   # LaTeX between $ signs has its own braces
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
        self.assertIn("\\sigma_p", text)
        self.assertIn("\\arg\\min", text)

    def test_italian_explanation_is_in_italian(self):
        r = allocate_request(self.ctx, req("beginner", BEGINNER, "it"))
        self.assertIn("Dalle tue risposte", r.explanation.steps[0].title)
        self.assertIn("Come è stato costruito", r.explanation.title)

    def test_the_currency_limit_exists_only_for_a_non_eur_view_and_uses_the_default_tolerance(self):
        eur = allocate_request(self.ctx, req("intermediate", INTERMEDIATE))
        self.assertNotIn("fx_share", [x.id for x in eur.limits])
        r = allocate_request(self.ctx, req("intermediate", INTERMEDIATE, currency="PLN"))
        row = next(x for x in r.limits if x.id == "fx_share")
        self.assertAlmostEqual(row.upper, fx_bound(self.ctx.limits["fx_share"].upper, r.profile.target_vol))
        self.assertGreater(fx_bound(0.30, 0.06), fx_bound(0.30, 0.12))          # calmer portfolio: larger share allowed

    def test_placeholders_used_by_the_texts_are_all_supplied(self):
        """If a placeholder were missing, str.format would raise: the loop above proves it; here the list is pinned."""
        self.assertEqual(placeholders(load_explanation()) - {"m_idea", "m_formula", "m_detail", "target_note"},
                         {"ccy", "cash_fx_clause", "ccy_sentence", "dd_alert", "dd_review", "equity_cap", "equity_w", "es", "fx", "fx_cap", "fx_clause", "fx_limit_text", "fx_weak", "k", "max_dd", "max_weight", "method",
                          "n_assets", "outside_note", "overall", "profile", "target_vol", "top_weight", "var", "vol"})


class TestTheory(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.ctx = ServiceContext.from_config(make_demo_engine())

    def test_theory_is_only_returned_when_asked(self):
        self.assertIsNone(allocate_request(self.ctx, req("beginner", BEGINNER)).theory)
        self.assertIsNotNone(allocate_request(self.ctx, req("beginner", BEGINNER, theory=True)).theory)

    def test_every_step_has_words_and_formulas_and_renders_in_both_languages_for_every_method(self):
        for method in METHODS:
            for lang in LANGS:
                th = allocate_request(self.ctx, req("beginner", BEGINNER, lang, method=method, theory=True)).theory
                self.assertEqual(len(th.steps), 12)
                self.assertIn("didattico" if lang == "it" else "teaching", th.intro)       # the didactic purpose is stated
                for s in th.steps:
                    self.assertTrue(s.words, s.id)
                    text = " ".join(s.words) + (s.example or "")
                    self.assertNotRegex(re.sub(r"\$[^$]*\$", "", text), r"\{[a-z_]+\}", s.id)
                if method == "risk_budget":
                    self.assertGreaterEqual(sum(1 for s in th.steps if s.formulas), 11)

    def test_the_key_formulas_are_present(self):
        th = allocate_request(self.ctx, req("beginner", BEGINNER, theory=True)).theory
        by = {s.id: " ".join(s.formulas) for s in th.steps}
        self.assertIn(r"\ln w_i", by["risk_budget"])
        self.assertIn(r"w_i(\Sigma w)_i = b_i", by["risk_budget"])
        self.assertIn("RC_i", by["euler"])
        self.assertIn(r"\hat\Sigma", by["covariance"])
        self.assertIn(r"\sigma_{\text{VaR}}", by["profile_math"])
        self.assertIn(r"q_{1\%}", by["risk_numbers_math"])

    def test_the_worked_example_of_risk_budgeting_is_numerically_true(self):
        """w = (1/3, 2/3), sigma = (10%, 5%), no correlation: both risk contributions are 0.001111."""
        import numpy as np
        w, s = np.array([1 / 3, 2 / 3]), np.array([0.10, 0.05])
        rc = w * (np.diag(s ** 2) @ w)
        self.assertAlmostEqual(rc[0], rc[1])
        self.assertAlmostEqual(rc[0], 0.001111, places=6)
        self.assertAlmostEqual((5.5 ** 2) / (6.5 ** 2), 0.716, places=2)          # the FX-share example of step 11: about 72%

    def test_all_theory_placeholders_are_supplied(self):
        self.assertLessEqual(theory_placeholders(load_theory()),
                             {"dd_alert", "dd_review", "fx", "fx_cap", "k", "max_dd", "es", "var", "target_vol", "vol", "rc_example", "target_note", "theory_ccy", "fx_reason", "ccy"})


class TestWhyOutside(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.ctx = ServiceContext.from_config(make_demo_engine())

    def test_every_limit_that_is_not_green_explains_why_and_green_ones_do_not(self):
        for lang in LANGS:
            r = allocate_request(self.ctx, req("beginner", BEGINNER, lang))
            for x in r.limits:
                if x.status in ("RED", "AMBER"):
                    self.assertGreater(len(x.note or ""), 50, x.id)
                else:
                    self.assertIsNone(x.note, x.id)
        self.assertEqual(set(load_explanation()["limit_causes"]), set(LIMIT_IDS))

    def test_the_explanation_names_the_limits_that_are_outside(self):
        r = allocate_request(self.ctx, req("beginner", BEGINNER))
        limits_step = next(s for s in r.explanation.steps if s.id == "limits")
        text = " ".join(limits_step.body)
        for x in r.limits:
            if x.status != "GREEN":
                self.assertIn(x.label, text)


if __name__ == "__main__":
    unittest.main()


class TestFormulaWords(unittest.TestCase):
    """The formulas are LaTeX written once; the words inside \\text{} follow the page language."""

    def test_every_word_in_a_formula_has_an_italian_version_or_is_a_symbol(self):
        import re
        import yaml
        from prm.service.explain import _formula_words, translate_formula
        table = _formula_words()["it"]
        formulas = [f for s in load_theory()["steps"] for f in s["formulas"]]
        formulas += yaml.safe_load(open("config/portfolio_check.yaml", encoding="utf-8"))["formulas"]
        for f in formulas:
            for w in re.findall(r"\\text\{([^{}]*)\}", f):
                if re.search(r"[a-z]{4,}", w):                                  # a real word, not a symbol like pln or hist
                    self.assertIn(w, table, f"no Italian for '{w}' in {f[:60]}")
            it = translate_formula(f, "it")
            self.assertEqual(translate_formula(f, "en"), f)
            self.assertEqual(it.count("{"), it.count("}"), it)                    # still balanced LaTeX

    def test_the_italian_page_gets_italian_words_in_the_formulas(self):
        th = allocate_request(TestTheory.ctx, req("beginner", BEGINNER, "it", theory=True)).theory
        text = " ".join(" ".join(s.formulas) for s in th.steps)
        self.assertIn("gradiente", text)
        self.assertNotIn("gradient:", text)


class TestNoPlainTextMath(unittest.TestCase):
    """Formulas must be real LaTeX between $ signs, never ASCII notation such as w' S w, sigma_p, sqrt(252) or sum_i."""

    PLAIN = re.compile(r"(w' ?S|\bsigma\b|\bsigma_|\brho_|\bVaR_|\bsqrt\(|\bsum_|\bsomma_|\bradice\(|\b[a-zA-Z]_[a-zA-Z0-9]\b|\bSigma\b|\bmu\b|\^2)")

    def test_explanation_steps_have_no_ascii_math_outside_dollar_signs(self):
        import yaml
        raw = yaml.safe_load(Path("config/explanation.yaml").read_text(encoding="utf-8"))
        bad = []

        def walk(o, path):
            if isinstance(o, dict):
                for k, v in o.items():
                    walk(v, path + [str(k)])
            elif isinstance(o, list):
                for i, v in enumerate(o):
                    walk(v, path + [str(i)])
            elif isinstance(o, str):
                t = re.sub(r"\$[^$]*\$", "", o)
                t = re.sub(r"\{[a-z_]+\}", "", t)          # placeholders such as {m_idea} are filled with text later
                if self.PLAIN.search(t):
                    bad.append((".".join(path), t[:80]))

        walk(raw["steps"], [])
        self.assertEqual(bad, [])


class TestNoPlainTextMathInTheOtherTexts(unittest.TestCase):
    """The info dialog, the questionnaire and the method comparison are drawn with real formulas too."""

    PLAIN = re.compile(r"(\bsqrt\(|\bradice\(|vol = |\bx sqrt|\bx radice|1 / sum|/ √|\bsigma_)")

    def test_no_ascii_formula_in_info_questionnaire_or_check_texts(self):
        import yaml
        bad = []

        def walk(o, path, name):
            if isinstance(o, dict):
                for k, v in o.items():
                    walk(v, path + [str(k)], name)
            elif isinstance(o, list):
                for i, v in enumerate(o):
                    walk(v, path + [str(i)], name)
            elif isinstance(o, str) and self.PLAIN.search(re.sub(r"\$[^$]*\$", "", o)):
                bad.append((name, ".".join(path)))

        for name in ("info", "questionnaire", "portfolio_check"):
            walk(yaml.safe_load(Path(f"config/{name}.yaml").read_text(encoding="utf-8")), [], name)
        self.assertEqual(bad, [])
