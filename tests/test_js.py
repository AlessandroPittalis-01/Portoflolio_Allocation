"""Runs the JavaScript tests of the page logic (node --test). Skipped when Node is not installed."""

import shutil
import subprocess
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


@unittest.skipUnless(shutil.which("node"), "Node.js not installed")
class TestJs(unittest.TestCase):
    def test_logic_tests_pass(self):
        r = subprocess.run(["node", "--test", str(ROOT / "tests" / "js" / "logic.test.mjs")], capture_output=True, text=True, timeout=120)
        self.assertEqual(r.returncode, 0, r.stdout[-2000:] + r.stderr[-2000:])


if __name__ == "__main__":
    unittest.main()
