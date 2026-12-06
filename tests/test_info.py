"""The info texts: every choice the site offers must have an honest pros / assumptions / cons entry in both languages."""

import tempfile
import unittest
from pathlib import Path

from prm.service.info import CATEGORIES, DEFAULT_INFO_PATH, KIND_FIELDS, LIMIT_TOPIC, info_for, load_info
from prm.service.questionnaire import load_questionnaire
from prm.allocation.build import METHODS
from prm.config import load_profiles

TOPICS = load_info()


class TestInfo(unittest.TestCase):
    def test_every_question_level_method_profile_and_limit_has_an_entry(self):
        q = load_questionnaire()
        need = set(q.questions) | {f"level_{lv}" for lv in q.raw["levels"]} | set(METHODS) | {"prudent", "balanced", "dynamic", "custom"}
        need |= {"portfolio_vol", "fx_share", "equity_weight", "max_weight", "class_risk_share", "var99_1d", "max_dd",
                 "es99_1d", "risk_shares", "in_sample", "target_status", "general_data"}
        self.assertEqual(need - set(TOPICS), set())
        self.assertEqual(LIMIT_TOPIC["equity_cap"], "equity_weight")

    def test_standard_profiles_match_the_profiles_file(self):
        """The text of a profile quotes its numbers: they must be the ones of config/profiles.yaml."""
        profiles = load_profiles()
        for name in ("prudent", "balanced", "dynamic"):
            p = profiles[name]
            text = TOPICS[name]["what"]["en"]
            self.assertIn(f"{p.equity_cap:.0%}".replace("%", "%"), text)
            self.assertIn(f"{abs(p.dd_review):.0%}", text)
            self.assertIn(f"{abs(p.dd_alert):.0%}", text)

    def test_every_topic_has_the_fields_of_its_kind_in_both_languages(self):
        for lang in ("en", "it"):
            info = info_for(TOPICS, lang)
            for tid, t in info.items():
                self.assertTrue(t["title"] and t["what"], tid)
                self.assertIn(t["category"], CATEGORIES, tid)
                for f in KIND_FIELDS[t["kind"]]:
                    self.assertGreaterEqual(len(t[f]), 1, f"{tid}.{f}.{lang}")

    def test_every_category_is_used_and_definitions_exist_for_the_modules(self):
        self.assertEqual({t["category"] for t in TOPICS.values()}, set(CATEGORIES))
        for m in ("module_allocation", "module_risk_metrics", "module_equity_research"):
            self.assertEqual(TOPICS[m]["kind"], "definition")
            self.assertEqual(TOPICS[m]["category"], "modules")

    def test_unknown_kind_or_category_is_rejected(self):
        import yaml
        for key, val in (("kind", "poem"), ("category", "nonsense")):
            bad = Path(tempfile.mkdtemp()) / "i.yaml"
            d = yaml.safe_load(DEFAULT_INFO_PATH.read_text(encoding="utf-8"))
            d["topics"]["hrp"][key] = val
            bad.write_text(yaml.safe_dump(d, allow_unicode=True), encoding="utf-8")
            with self.assertRaises(ValueError):
                load_info(bad)

    def test_cons_are_never_empty_placeholders(self):
        for tid, t in TOPICS.items():
            if t.get("kind", "decision") != "decision":
                continue
            for lang in ("en", "it"):
                for item in t["cons"][lang]:
                    self.assertGreater(len(item), 15, f"{tid}: cons too short to be informative")

    def test_missing_language_is_rejected(self):
        bad = Path(tempfile.mkdtemp()) / "i.yaml"
        bad.write_text(DEFAULT_INFO_PATH.read_text(encoding="utf-8").replace("Pros", "Pros"), encoding="utf-8")
        import yaml
        d = yaml.safe_load(bad.read_text(encoding="utf-8"))
        del d["topics"]["hrp"]["cons"]["it"]
        bad.write_text(yaml.safe_dump(d, allow_unicode=True), encoding="utf-8")
        with self.assertRaises(ValueError):
            load_info(bad)


if __name__ == "__main__":
    unittest.main()
