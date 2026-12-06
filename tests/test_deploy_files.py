"""The container must never carry market data, tokens or secrets."""

import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


class TestDeployFiles(unittest.TestCase):
    def test_dockerignore_excludes_data_and_secrets(self):
        lines = set((ROOT / ".dockerignore").read_text().split())
        for must in ("data/", "snapshot/", "tokens.json", ".env", ".git"):
            self.assertIn(must, lines)

    def test_dockerfile_copies_only_code_and_config(self):
        copies = [l for l in (ROOT / "Dockerfile").read_text().splitlines() if l.startswith("COPY")]
        for l in copies:
            self.assertFalse(any(bad in l for bad in ("data", "snapshot", "tokens", ".env")), l)

    def test_dockerfile_runs_demo_server_behind_proxy(self):
        text = (ROOT / "Dockerfile").read_text()
        self.assertIn("PRM_BEHIND_PROXY=1", text)
        self.assertIn("prm.service.serve", text)
        self.assertNotIn("PRM_SNAPSHOT", text)

    def test_gitignore_keeps_snapshot_and_tokens_out_of_git(self):
        ignored = (ROOT / ".gitignore").read_text()
        self.assertIn("snapshot/", ignored)
        self.assertIn("tokens.json", ignored)


if __name__ == "__main__":
    unittest.main()
