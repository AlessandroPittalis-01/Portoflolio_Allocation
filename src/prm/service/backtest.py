"""Backtest of the portfolio chosen by one request: walk-forward over the history, same rules as the allocation.

Nothing leaves this module but results (curves sampled weekly, numbers, texts): never prices or returns.
Honest limits (written in the answer): the equity budget is solved once on all the data; the ETF universe is today's.
"""

from __future__ import annotations

import math
from dataclasses import replace
from functools import lru_cache

import numpy as np
import pandas as pd
import yaml

from prm.allocation.build import AllocationError, METHODS, solve_equity_budget
from prm.backtest.engine import BENCHMARK, walk_forward
from prm.backtest.report import summarise
from prm.backtest.settings import load_backtest
from prm.backtest.simulate import simulate
from prm.config import REPO_ROOT
from prm.risk.metrics import TRADING_DAYS, drawdown_series
from prm.service.allocate import ServiceContext, base_returns
from prm.service.errors import ServiceError
from prm.service.mapping import map_answers
from prm.service.questionnaire import validate_answers
from prm.service.schemas import AllocateRequest

TEXT_PATH = REPO_ROOT / "config" / "backtest_text.yaml"
CONTRIBUTION = 1000.0          # monthly money added; it does not change the time-weighted curves


@lru_cache(maxsize=1)
def load_text() -> dict:
    with open(TEXT_PATH, "r", encoding="utf-8") as f:
        raw = yaml.safe_load(f)
    for key in ("title", "intro", "simple", "why_title", "why", "limits_title", "limits", "demo_note"):
        if key not in raw:
            raise ValueError(f"backtest_text.yaml: missing '{key}'")
    return raw


def _pct(x: float, d: int = 1) -> str:
    return f"{x * 100:.{d}f}%"


def _weekly(s: pd.Series) -> pd.Series:
    return s.groupby(pd.Grouper(freq="W-FRI")).last().dropna()


def _class_shares(sched: dict, classes: pd.Series) -> pd.DataFrame:
    rows = {}
    for d, w in sched.items():
        by = w.groupby(classes.reindex(w.index).fillna("other")).sum()
        rows[d] = by / by.sum()
    return pd.DataFrame(rows).T.fillna(0.0).sort_index()


def run_backtest(ctx: ServiceContext, request: AllocateRequest) -> dict:
    """Result dict (the API wraps it in BacktestOut). Raises ServiceError when no rebalance date is possible."""
    q, data, lang = ctx.questionnaire, ctx.data, request.language
    answers = validate_answers(q, request.level, request.answers, lang)
    mapped = map_answers(q, request.level, answers, ctx.anchors, request.options.currency)
    profile, method = mapped.profile, request.options.method
    currency, base, _ = base_returns(data, mapped.currency, mapped.hedge)
    bt = load_backtest()
    bt = replace(bt, methods=tuple(METHODS))
    try:
        spec, _, _ = solve_equity_budget(base, data.local, data.meta, data.spec, profile, data.spec.covariance, min_window=500)
        wf = walk_forward(base, data.local, data.meta, spec, profile, spec.covariance, bt)
    except AllocationError as exc:
        raise ServiceError("allocation_failed", q.message("error_allocation", lang, detail=str(exc))) from exc
    if not wf.schedules[method] or not wf.schedules.get(BENCHMARK):
        raise ServiceError("allocation_failed", q.message("error_allocation", lang, detail="history too short for a backtest"))

    start = max(min(wf.schedules[method]), wf.benchmark_start)       # common period: the fair comparison
    names = [*METHODS, BENCHMARK]
    sims, summ = {}, {}
    for n in names:
        sub = {d: w for d, w in wf.schedules[n].items() if d >= start}
        if not sub:
            continue
        sims[n] = simulate(base, sub, CONTRIBUTION, bt.cost_bps, profile.rebalance_band_pp)
        summ[n] = summarise(sims[n], profile)
    mine, bench = summ[method], summ[BENCHMARK]
    years, n_m = mine["years"], len(summ) - 1

    def wealth(n: str) -> pd.Series:
        r = sims[n].twr.iloc[1:]
        return 100.0 * (1 + r).cumprod()

    curves = {"mine": wealth(method), "benchmark": wealth(BENCHMARK), "equal_weight": wealth("equal_weight")}
    first = max(c.index.min() for c in curves.values())
    weekly = {k: _weekly(v.loc[first:] / v.loc[first:].iloc[0] * 100.0) for k, v in curves.items()}
    dd = {k: _weekly(drawdown_series(v.pct_change().dropna().loc[first:])) for k, v in curves.items()}
    idx = weekly["mine"].index.intersection(weekly["benchmark"].index).intersection(weekly["equal_weight"].index)

    classes = data.meta["asset_class"]
    shares = _class_shares({d: w for d, w in wf.schedules[method].items() if d >= start}, classes)
    metric_rows = []
    for n in names:
        if n not in summ:
            continue
        s = summ[n]
        metric_rows.append({"id": n, "twr_ann": s["twr_ann"], "vol_ann": s["vol_ann"], "max_dd": s["max_dd"],
                            "max_underwater_years": s["max_underwater_years"], "turnover_ann": s["turnover_ann"],
                            "costs_share_ann": (s["costs_pln"] / max(s["final_value_pln"], 1e-9)) / years if years else float("nan")})
    dd_rank = 1 + sum(1 for n in METHODS if n in summ and summ[n]["max_dd"] > mine["max_dd"])     # 1 = mildest fall
    noise = mine["vol_ann"] / math.sqrt(years) * 100 if years else float("nan")                     # std. error of a mean return, in points
    diff = (mine["twr_ann"] - bench["twr_ann"]) * 100
    t = load_text()
    p = {"years": f"{years:.1f}", "start": str(idx[0].date()), "end": str(idx[-1].date()), "twr": _pct(mine["twr_ann"]), "dd": _pct(mine["max_dd"]),
         "b_twr": _pct(bench["twr_ann"]), "b_dd": _pct(bench["max_dd"]), "b_vol": _pct(bench["vol_ann"]), "vol": _pct(mine["vol_ann"]),
         "target": _pct(profile.target_vol), "dd_rank": dd_rank, "n": n_m, "diff": f"{abs(diff):.1f}", "noise": f"{noise:.1f}",
         "bps": f"{bt.cost_bps:g}", "cost": _pct(metric_rows[METHODS.index(method)]["costs_share_ann"], 2) if method in summ else "n/a",
         "turn": _pct(mine["turnover_ann"], 0)}
    f = lambda block: block[lang].format(**p)
    why = [f(t["why"]["principle"]), f(t["why"]["risk"]), f(t["why"]["noise_big" if abs(diff) > noise else "noise_small"]), f(t["why"]["costs"])]
    return {
        "currency": currency, "method": method, "start": p["start"], "end": p["end"], "years": years, "cost_bps": bt.cost_bps,
        "n_rebalances": len(sims[method].trades), "title": t["title"][lang], "intro": t["intro"][lang], "simple": f(t["simple"]),
        "why_title": t["why_title"][lang], "why": why, "limits_title": t["limits_title"][lang], "limits": [x[lang] for x in t["limits"]],
        "demo_note": t["demo_note"][lang] if data.is_demo else None,
        "dates": [str(d.date()) for d in idx],
        "wealth": {k: [round(float(v), 2) for v in weekly[k].loc[idx]] for k in weekly},
        "drawdown": {k: [round(float(v), 4) for v in dd[k].reindex(idx).fillna(0.0)] for k in dd},
        "class_dates": [str(d.date()) for d in shares.index],
        "class_shares": {c: [round(float(v), 4) for v in shares[c]] for c in shares.columns},
        "metrics": metric_rows, "noise_pp": float(noise), "diff_vs_benchmark_pp": float(diff),
    }
