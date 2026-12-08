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


def _garch_t(rng: np.random.Generator, n: int, daily_sd: float, alpha: float = 0.08, beta: float = 0.90, df: int = 5) -> np.ndarray:
    """Zero-mean returns with volatility clustering (GARCH(1,1)) and fat tails (Student t, unit variance).

    The unconditional daily standard deviation is ``daily_sd``; alpha, beta and df are typical textbook values for
    equity-like series (persistence 0.98, tails between a normal and a very heavy one). Fixed in advance, not tuned.
    """
    omega = daily_sd ** 2 * (1 - alpha - beta)
    z = rng.standard_t(df, n) / np.sqrt(df / (df - 2))
    h, out = daily_sd ** 2, np.empty(n)
    for i in range(n):
        out[i] = np.sqrt(h) * z[i]
        h = omega + alpha * out[i] ** 2 + beta * h
    return out


def make_demo_engine(years: int = 8, seed: int = 7, end: str | None = None) -> EngineData:
    """Invented market with realistic textbook features: volatility clusters, fat tails, a bond-equity correlation near zero,
    equity vol ~15% (EM ~19%), government bonds ~4%, gold ~15%, EUR/PLN ~5-6%, EUR/USD ~7%. Still synthetic: never a statement about real markets."""
    rng = np.random.default_rng(seed)
    end = end or str(pd.Timestamp.today().normalize().date())
    idx = pd.bdate_range(end=end, periods=252 * years, name="date")
    n = len(idx)
    mkt = _garch_t(rng, n, 0.0095) + 0.00024                      # world equity factor, ~6% a year drift
    rates = _garch_t(rng, n, 0.0025) + 0.00008                    # euro rates factor
    local = pd.DataFrame(index=idx)
    local["demo_world_equity"] = mkt + rng.normal(0, 0.0015, n)
    local["demo_world_equity_2"] = mkt + rng.normal(0, 0.0012, n)
    local["demo_em_equity"] = 0.8 * (mkt - 0.00024) + 0.0002 + _garch_t(rng, n, 0.0092)
    local["demo_govt_bond"] = rates - 0.02 * (mkt - 0.00024) + rng.normal(0, 0.0006, n)
    local["demo_inflation_bond"] = 0.5 * rates + 0.08 * (mkt - 0.00024) + 0.00005 + rng.normal(0, 0.0028, n)
    local["demo_gold"] = 0.00016 + 0.10 * (mkt - 0.00024) + _garch_t(rng, n, 0.0092)
    local["demo_cash"] = 0.00008 + rng.normal(0, 0.0002, n)
    # the sample mean of a short fat-tailed sample is mostly noise: set the drift to the intended annual figures (a stated assumption)
    drift = pd.Series({"demo_world_equity": 0.06, "demo_world_equity_2": 0.06, "demo_em_equity": 0.065, "demo_govt_bond": 0.02,
                       "demo_inflation_bond": 0.02, "demo_gold": 0.04, "demo_cash": 0.02}) / 252
    local = local - local.mean() + drift
    fx = _garch_t(rng, n, 0.0035) + 0.05 * (mkt - 0.00024)        # PLN weakens a little when equities fall
    pln = (1 + local).mul(1 + fx, axis=0) - 1
    eurusd = _garch_t(rng, n, 0.0044) - 0.03 * (mkt - 0.00024)     # USD per EUR, ~7% a year; the dollar gains a little when equities fall
    usdpln = pd.Series((1 + fx) / (1 + eurusd) - 1, index=idx)      # PLN per USD = (PLN per EUR) / (USD per EUR)
    meta = pd.DataFrame({"asset_class": pd.Series(CLASSES), "scope": pd.Series(SCOPES), "core": True, "selected": True,
                         "currency": "EUR", "history_years": float(years), "excluded_because": "",
                         "category": pd.Series({k: f"c_{k}" for k in CLASSES})})
    path = Path(tempfile.mkdtemp()) / "portfolio.yaml"
    path.write_text(DEMO_PORTFOLIO, encoding="utf-8")
    catalog = {k: {"name": v, "isin": None} for k, v in NAMES.items()}
    return EngineData(pln, local, meta, load_portfolio(path), as_of=str(idx.max().date()), is_demo=True, catalog=catalog, usdpln=usdpln)
