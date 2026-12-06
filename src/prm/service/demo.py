"""Synthetic data for the demo site: lets the site run, and be tested, without any market data.

Everything here is invented (random walks). The answer carries ``is_demo = true`` and a visible warning.
"""

from __future__ import annotations

import tempfile
from pathlib import Path

import numpy as np
import pandas as pd

from prm.allocation.spec import load_portfolio
from prm.service.allocate import EngineData

DEMO_PORTFOLIO = """allocation:
  class_budgets: {equity: 0.60, bond: 0.28, real: 0.12}
  max_etfs: {equity: 2, bond: 2, real: 1}
  selection: {rho_max: 0.9, min_overlap_days: 500, min_history_years: 5, switch_margin: 0.10}
  secondary_share: {equity: 0.2, bond: 0.3}
  benchmark_60_40: {equity: demo_world_equity, bond: demo_govt_bond}
"""

CLASSES = {"demo_world_equity": "equity", "demo_world_equity_2": "equity", "demo_em_equity": "equity",
           "demo_govt_bond": "bond", "demo_inflation_bond": "bond", "demo_gold": "real", "demo_cash": "cash"}
SCOPES = {"demo_world_equity": "broad", "demo_world_equity_2": "broad", "demo_em_equity": "regional"}
NAMES = {"demo_world_equity": "DEMO - World equity (synthetic)", "demo_world_equity_2": "DEMO - Developed equity (synthetic)",
         "demo_em_equity": "DEMO - Emerging equity (synthetic)", "demo_govt_bond": "DEMO - Euro government bonds (synthetic)",
         "demo_inflation_bond": "DEMO - Inflation-linked bonds (synthetic)", "demo_gold": "DEMO - Gold (synthetic)",
         "demo_cash": "DEMO - Overnight rate (synthetic)"}


def make_demo_engine(years: int = 8, seed: int = 7, end: str | None = None) -> EngineData:
    rng = np.random.default_rng(seed)
    end = end or str(pd.Timestamp.today().normalize().date())
    idx = pd.bdate_range(end=end, periods=252 * years, name="date")
    n = len(idx)
    mkt = rng.normal(0.0003, 0.009, n)
    rates = rng.normal(0.0001, 0.003, n)
    local = pd.DataFrame(index=idx)
    local["demo_world_equity"] = mkt + rng.normal(0, 0.002, n)
    local["demo_world_equity_2"] = mkt + rng.normal(0, 0.0012, n)
    local["demo_em_equity"] = 0.7 * mkt + rng.normal(0, 0.008, n)
    local["demo_govt_bond"] = rates + rng.normal(0, 0.0007, n)
    local["demo_inflation_bond"] = 0.4 * rates + rng.normal(0, 0.004, n)
    local["demo_gold"] = rng.normal(0.0002, 0.008, n)
    local["demo_cash"] = rng.normal(0.0001, 0.0003, n)
    fx = rng.normal(0, 0.0035, n)
    pln = (1 + local).mul(1 + fx, axis=0) - 1
    meta = pd.DataFrame({"asset_class": pd.Series(CLASSES), "scope": pd.Series(SCOPES), "core": True, "selected": True,
                         "currency": "EUR", "history_years": float(years), "excluded_because": "",
                         "category": pd.Series({k: f"c_{k}" for k in CLASSES})})
    path = Path(tempfile.mkdtemp()) / "portfolio.yaml"
    path.write_text(DEMO_PORTFOLIO, encoding="utf-8")
    catalog = {k: {"name": v, "isin": None} for k, v in NAMES.items()}
    return EngineData(pln, local, meta, load_portfolio(path), as_of=str(idx.max().date()), is_demo=True, catalog=catalog)
