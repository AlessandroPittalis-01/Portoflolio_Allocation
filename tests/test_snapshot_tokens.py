"""Snapshot export / load / age, invitation tokens and rate limiter."""

import json
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pandas as pd

from prm.service.demo import make_demo_engine
from prm.service.snapshot import SnapshotError, age_days, export_snapshot, load_snapshot
from prm.service.tokens import RateLimiter, TokenStore, main as tokens_main
from prm.service.allocate import ServiceContext, allocate_request
from prm.service.schemas import AllocateRequest


def write_processed(folder: Path):
    """The three files stages 02-03 leave in data/processed, built from the demo world."""
    eng = make_demo_engine()
    eng.pln.to_csv(folder / "returns_pln.csv")
    eng.local.to_csv(folder / "returns_local.csv")
    sel = eng.meta.reset_index().rename(columns={"index": "asset_id"})[["asset_id", "selected", "excluded_because", "history_years", "category", "currency"]]
    sel.to_csv(folder / "selection.csv", index=False)
    eng.usdpln.rename("usdpln").to_csv(folder / "usdpln.csv", index_label="date", header=True)      # stage 03 writes this too
    return eng


class TestSnapshot(unittest.TestCase):
    def test_export_and_load_round_trip_gives_the_same_allocation(self):
        import prm.service.snapshot as snap
        tmp = Path(tempfile.mkdtemp())
        eng = write_processed(tmp)
        # the universe file has real ETFs: for the round trip we only need the demo ids, so build meta from the demo universe
        original = snap.load_universe
        snap.load_universe = lambda *a, **k: ({}, [])
        original_build = snap.build_meta
        snap.build_meta = lambda selection, assets: eng.meta
        try:
            from prm.service.demo import DEMO_PORTFOLIO
            pf = tmp / "p.yaml"
            pf.write_text(DEMO_PORTFOLIO, encoding="utf-8")
            now = datetime(2026, 12, 6, 8, 0, tzinfo=timezone.utc)
            m = export_snapshot(tmp, tmp / "snap", portfolio_path=pf, now=now)
            data, m2 = load_snapshot(tmp / "snap", portfolio_path=pf)
        finally:
            snap.load_universe, snap.build_meta = original, original_build
        self.assertEqual(m, m2)
        self.assertEqual(m["as_of"], str(eng.pln.index.max().date()))
        self.assertEqual(data.pln.shape, eng.pln.shape)
        self.assertEqual(data.meta["core"].dtype, bool)
        self.assertIsNotNone(data.usdpln)                       # the dollar series travels with the snapshot
        self.assertEqual(len(data.usdpln), len(eng.usdpln))
        req_usd = AllocateRequest(schema_version="1", level="beginner", answers={"horizon_years": 12, "loss_reaction": "wait", "needs_money_within_3y": False, "income_stability": "stable", "base_currency": "usd", "emergency_fund": "gt6", "objective": "growth"})
        self.assertEqual(allocate_request(ServiceContext.from_config(data), req_usd).currency, "USD")
        req = AllocateRequest(schema_version="1", level="beginner", answers={"horizon_years": 12, "loss_reaction": "wait", "needs_money_within_3y": False, "income_stability": "stable", "base_currency": "pln", "emergency_fund": "gt6", "objective": "growth"})
        a = allocate_request(ServiceContext.from_config(eng), req)
        b = allocate_request(ServiceContext.from_config(data), req)
        self.assertEqual([(w.asset_id, w.weight) for w in a.weights], [(w.asset_id, w.weight) for w in b.weights])

    def test_missing_files_are_reported_clearly(self):
        with self.assertRaises(SnapshotError):
            export_snapshot(Path(tempfile.mkdtemp()), Path(tempfile.mkdtemp()) / "x")
        with self.assertRaises(SnapshotError):
            load_snapshot(Path(tempfile.mkdtemp()))

    def test_wrong_format_is_refused(self):
        tmp = Path(tempfile.mkdtemp())
        write_processed(tmp)
        (tmp / "manifest.json").write_text(json.dumps({"format": 99, "as_of": "2026-01-01"}))
        for n in ("pln.csv.gz", "local.csv.gz"):
            pd.DataFrame({"date": ["2026-01-01"], "a": [0.0]}).to_csv(tmp / n, index=False)
        (tmp / "meta.csv").write_text("asset_id\n")
        (tmp / "catalog.json").write_text("{}")
        with self.assertRaises(SnapshotError):
            load_snapshot(tmp)

    def test_age_counts_from_the_last_data_date(self):
        m = {"as_of": "2026-11-26"}
        self.assertAlmostEqual(age_days(m, datetime(2026, 12, 6, tzinfo=timezone.utc)), 10.0)


class TestTokens(unittest.TestCase):
    def setUp(self):
        self.path = Path(tempfile.mkdtemp()) / "t.json"
        self.store = TokenStore(self.path)

    def test_only_hashes_are_stored(self):
        t = self.store.create("a@b.c", 30)
        self.assertNotIn(t, self.path.read_text())
        self.assertEqual(self.store.verify(t), "a@b.c")

    def test_unknown_expired_and_empty_tokens(self):
        t = self.store.create("a@b.c", 1, now=datetime(2026, 1, 1, tzinfo=timezone.utc))
        self.assertIsNone(self.store.verify(t, datetime(2026, 1, 3, tzinfo=timezone.utc)))
        self.assertEqual(self.store.verify(t, datetime(2026, 1, 1, 12, tzinfo=timezone.utc)), "a@b.c")
        self.assertIsNone(self.store.verify("nope"))
        self.assertIsNone(self.store.verify(None))
        self.assertIsNone(self.store.verify(""))

    def test_new_token_replaces_the_old_one_and_revoke_works(self):
        t1 = self.store.create("a@b.c", 30)
        t2 = self.store.create("a@b.c", 30)
        self.assertIsNone(self.store.verify(t1))
        self.assertEqual(self.store.verify(t2), "a@b.c")
        self.assertEqual(self.store.revoke("a@b.c"), 1)
        self.assertIsNone(self.store.verify(t2))
        self.assertEqual(self.store.list(), [])

    def test_days_must_be_positive(self):
        with self.assertRaises(ValueError):
            self.store.create("a@b.c", 0)

    def test_command_line(self):
        import contextlib, io
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            self.assertEqual(tokens_main(["create", "--file", str(self.path), "--email", "x@y.z", "--days", "5"]), 0)
            self.assertEqual(tokens_main(["list", "--file", str(self.path)]), 0)
        self.assertIn("x@y.z", out.getvalue())


class TestRateLimiter(unittest.TestCase):
    def test_sliding_window_per_key(self):
        now = [0.0]
        rl = RateLimiter(2, 60, clock=lambda: now[0])
        self.assertEqual([rl.allow("a"), rl.allow("a"), rl.allow("a"), rl.allow("b")], [True, True, False, True])
        now[0] = 61
        self.assertTrue(rl.allow("a"))


if __name__ == "__main__":
    unittest.main()
