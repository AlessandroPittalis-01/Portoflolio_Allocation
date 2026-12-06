"""Guards on the page sources: every info topic the page uses exists, texts exist in both languages, categories are titled."""

import re
import unittest
from pathlib import Path

from prm.service.info import CATEGORIES, load_info

STATIC = Path(__file__).resolve().parents[1] / "src" / "prm" / "service" / "static"
JS = (STATIC / "app.js").read_text(encoding="utf-8")
HTML = (STATIC / "index.html").read_text(encoding="utf-8")
I18N = (STATIC / "i18n.js").read_text(encoding="utf-8")
TOPICS = load_info()


def used_topics() -> set[str]:
    found = set(re.findall(r'infoButton\("([a-z_0-9]+)",', JS))          # infoButton("module_allocation", ...)
    found |= set(re.findall(r'\binfo\("([a-z_0-9]+)"', JS))              # info("weight", ...)
    found |= set(re.findall(r'\bhd\([^,()]*(?:\([^()]*\))?, "([a-z_0-9]+)"\)', JS))   # hd(t("weights"), "weight")
    found |= set(re.findall(r'heading\(\$\("[^"]+"\), [^,]+(?:\([^()]*\))?, "([a-z_0-9]+)"\)', JS))
    found |= set(re.findall(r'\[t\("\w+"\), "([a-z_0-9]+)"\]', JS))      # table headers
    found |= set(re.findall(r'\["[a-z]+", "(module_[a-z_]+)"\]', JS))           # module list
    found |= set(re.findall(r'data-topic="([a-z_0-9]+)"', HTML))
    concepts = re.search(r"const CONCEPTS = \[(.*?)\]", JS).group(1)
    found |= set(re.findall(r'"([a-z_0-9]+)"', concepts))
    return {f for f in found if not f.startswith("__")}


class TestSiteGuard(unittest.TestCase):
    def test_the_scan_finds_the_topics(self):
        used = used_topics()
        self.assertGreaterEqual(len(used), 28, sorted(used))      # if a regex stops matching this fails
        for must in ("module_allocation", "module_risk_metrics", "module_equity_research", "levels_def", "access_token",
                     "etf_ucits", "isin", "asset_classes", "weight", "limit_bound", "limit_status", "risk_numbers",
                     "limits_def", "how_to_build", "cautions", "why_profile", "overall_status", "data_as_of",
                     "profile_params", "dd_levels", "long_only", "rebalancing", "diversification", "correlation",
                     "covariance_shrinkage"):
            self.assertIn(must, used)

    def test_every_topic_used_by_the_page_exists(self):
        self.assertEqual(used_topics() - set(TOPICS), set())

    def test_every_topic_is_reachable_from_the_page_or_the_glossary(self):
        """Nothing in info.yaml is dead: the glossary lists them all (checked in the browser test); here the categories exist in the page."""
        for c in CATEGORIES:
            self.assertEqual(len(re.findall(rf"cat_{c}:", I18N)), 2, c)

    def test_english_and_italian_ui_have_the_same_keys(self):
        en, it = I18N.split("    it: {")
        keys = lambda block: set(re.findall(r"(?:^\s+|,\s)([a-z_0-9]+): ", block, re.M))
        self.assertEqual(keys(en) - keys(it) - {"en"}, set())
        self.assertEqual(keys(it) - keys(en), set())

    def test_three_modules_only_one_open(self):
        for k in ("m_alloc", "m_risk", "m_eq"):
            self.assertEqual(len(re.findall(rf"\b{k}:", I18N)), 2)
        for gone in ("m_dd", "m_fx", "m_cmp", "m_how"):
            self.assertNotIn(f"{gone}:", I18N)


if __name__ == "__main__":
    unittest.main()
