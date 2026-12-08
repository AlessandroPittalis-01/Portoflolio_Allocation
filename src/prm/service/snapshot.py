"""Data snapshot: what the API reads. Written by the owner's pipeline, read at start-up, never sent to users.

Files in the snapshot folder: pln.csv.gz, local.csv.gz (daily returns), meta.csv (asset classes), catalog.json (names, ISINs),
manifest.json (creation time, last data date). A user of the site only ever receives results computed from it.
"""

from __future__ import annotations

import json
from datetime import datetime, timezone
from pathlib import Path

import pandas as pd

from prm.allocation.build import build_meta
from prm.allocation.spec import DEFAULT_PORTFOLIO_PATH, load_portfolio
from prm.data.universe import load_universe
from prm.service.allocate import EngineData

FORMAT = 1


class SnapshotError(Exception):
    pass


def export_snapshot(processed_dir: Path | str, out_dir: Path | str, universe_path=None, portfolio_path=DEFAULT_PORTFOLIO_PATH,
                    now: datetime | None = None) -> dict:
    """Copy the outputs of stages 02-03 into a snapshot folder and write its manifest. Returns the manifest."""
    processed, out = Path(processed_dir), Path(out_dir)
    for name in ("returns_pln.csv", "returns_local.csv", "selection.csv"):
        if not (processed / name).exists():
            raise SnapshotError(f"{processed / name} not found: run stages 01-03 first")
    pln = pd.read_csv(processed / "returns_pln.csv", index_col="date", parse_dates=True)
    local = pd.read_csv(processed / "returns_local.csv", index_col="date", parse_dates=True)
    _, assets = load_universe(universe_path) if universe_path else load_universe()
    meta = build_meta(pd.read_csv(processed / "selection.csv"), assets)
    out.mkdir(parents=True, exist_ok=True)
    pln.to_csv(out / "pln.csv.gz")
    if (processed / "usdpln.csv").exists():                       # optional: needed only for the USD view
        pd.read_csv(processed / "usdpln.csv", index_col="date", parse_dates=True)["usdpln"].to_csv(out / "usdpln.csv.gz", index_label="date", header=True)
    local.to_csv(out / "local.csv.gz")
    meta.to_csv(out / "meta.csv", index_label="asset_id")
    catalog = {a.id: {"name": a.name, "isin": a.isin} for a in assets}
    (out / "catalog.json").write_text(json.dumps(catalog, indent=1), encoding="utf-8")
    now = now or datetime.now(timezone.utc)
    manifest = {"format": FORMAT, "created_utc": now.isoformat(timespec="seconds"), "as_of": str(pln.index.max().date()),
                "n_days": int(len(pln)), "n_assets": int(pln.shape[1])}
    (out / "manifest.json").write_text(json.dumps(manifest, indent=1), encoding="utf-8")
    load_portfolio(portfolio_path)           # fail now, not at the first request, if the portfolio file is broken
    return manifest


def load_snapshot(folder: Path | str, portfolio_path=DEFAULT_PORTFOLIO_PATH) -> tuple[EngineData, dict]:
    folder = Path(folder)
    try:
        manifest = json.loads((folder / "manifest.json").read_text(encoding="utf-8"))
        pln = pd.read_csv(folder / "pln.csv.gz", index_col="date", parse_dates=True)
        local = pd.read_csv(folder / "local.csv.gz", index_col="date", parse_dates=True)
        meta = pd.read_csv(folder / "meta.csv", index_col="asset_id")
        catalog = json.loads((folder / "catalog.json").read_text(encoding="utf-8"))
    except FileNotFoundError as exc:
        raise SnapshotError(f"snapshot incomplete in {folder}: {exc}") from exc
    if manifest.get("format") != FORMAT:
        raise SnapshotError(f"snapshot format {manifest.get('format')} not supported (expected {FORMAT})")
    meta["core"] = meta["core"].astype(bool)
    meta["selected"] = meta["selected"].astype(bool)
    meta["excluded_because"] = meta["excluded_because"].astype(object).where(meta["excluded_because"].notna(), "")
    usd_path = folder / "usdpln.csv.gz"
    usdpln = pd.read_csv(usd_path, index_col="date", parse_dates=True)["usdpln"] if usd_path.exists() else None
    data = EngineData(pln, local, meta, load_portfolio(portfolio_path), as_of=manifest["as_of"], catalog=catalog, usdpln=usdpln)
    return data, manifest


def age_days(manifest: dict, now: datetime | None = None) -> float:
    """Days since the last data date of the snapshot (what matters for the user, not the file date)."""
    now = now or datetime.now(timezone.utc)
    last = datetime.fromisoformat(manifest["as_of"]).replace(tzinfo=timezone.utc)
    return (now - last).total_seconds() / 86400
