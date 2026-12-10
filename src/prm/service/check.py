"""Check an existing portfolio (how far from the model, how to rebalance) and compare the allocation methods.

Pure functions of the data already in memory: no download, no storage of the holdings (the service is stateless).
All statistics here are HISTORICAL and IN-SAMPLE: fixed weights, rebalanced daily, no costs, no taxes. They describe the
past of one short window and are never forecasts (docs/METHODOLOGY.md, section 16).
"""

from __future__ import annotations

import math
from functools import lru_cache
from pathlib import Path

import numpy as np
import pandas as pd
import yaml

from prm.allocation.build import METHODS, Allocation
from prm.config import REPO_ROOT, Profile
from prm.risk.contributions import fx_variance_share, risk_contributions
from prm.service.explain import translate_formula
from prm.risk.metrics import hist_var_es, max_drawdown
from prm.risk.monitor import class_risk_gap
from prm.service.errors import ServiceError

DEFAULT_CHECK_PATH = REPO_ROOT / "config" / "portfolio_check.yaml"
LANGS = ("en", "it")
MIN_HISTORY_DAYS = 500
TINY_TRADE = 0.005             # a trade below 0.5% of the portfolio is not worth making
MIN_WEIGHT = 0.0005


# ------------------------------------------------------------------ texts
@lru_cache(maxsize=2)
def _load(path: str) -> dict:
    raw = yaml.safe_load(Path(path).read_text(encoding="utf-8"))
    for key in ("check_steps", "decision", "cash", "formulas", "check_title", "compare_title", "methods", "reading", "your_notes"):
        if key not in raw:
            raise ValueError(f"portfolio_check.yaml: missing '{key}'")
    for lang in LANGS:
        for s in raw["check_steps"]:
            if not s["title"].get(lang) or not s["body"].get(lang):
                raise ValueError(f"portfolio_check.yaml: step '{s['id']}' lacks '{lang}'")
        for grp in ("decision", "cash"):
            for k, v in raw[grp].items():
                if not v.get(lang):
                    raise ValueError(f"portfolio_check.yaml: {grp}.{k} lacks '{lang}'")
        for k, v in raw["your_notes"].items():
            if not v.get(lang):
                raise ValueError(f"portfolio_check.yaml: your_notes.{k} lacks '{lang}'")
        if not raw["reading"].get(lang):
            raise ValueError(f"portfolio_check.yaml: reading lacks '{lang}'")
    for m in METHODS:
        for part in ("plain", "math", "assumes", "weakness"):
            for lang in LANGS:
                if not str(raw["methods"].get(m, {}).get(part, {}).get(lang, "")).strip():
                    raise ValueError(f"portfolio_check.yaml: method '{m}' lacks {part}/{lang}")
    return raw


def load_check_texts(path: Path | str = DEFAULT_CHECK_PATH) -> dict:
    return _load(str(path))


def money(x: float, ccy: str = "PLN") -> str:
    return f"{x:,.0f}".replace(",", " ") + " " + ccy


# ------------------------------------------------------------------ the universe and the holdings
def universe(data) -> list[dict]:
    """ETFs the engine has a history for: what the user can pick from. Never the prices."""
    out = []
    for a in data.pln.columns:
        cls = data.meta["asset_class"].get(a) if "asset_class" in data.meta else None
        if cls is None or pd.isna(cls) or data.pln[a].dropna().shape[0] < MIN_HISTORY_DAYS:
            continue
        info = data.catalog.get(a, {})
        out.append({"asset_id": a, "name": info.get("name", a), "isin": info.get("isin"), "asset_class": str(cls)})
    return sorted(out, key=lambda r: (r["asset_class"], r["name"]))


def validate_holdings(ctx, holdings, lang: str) -> pd.Series:
    """Amounts in PLN by asset id. Raises ServiceError (unknown ETF, duplicate, too little history)."""
    q, ok = ctx.questionnaire, {u["asset_id"] for u in universe(ctx.data)}
    amounts: dict[str, float] = {}
    for h in holdings:
        if h.asset_id not in ok:
            raise ServiceError("invalid_holdings", q.message("error_holdings_unknown", lang, asset=h.asset_id), "holdings")
        if h.asset_id in amounts:
            raise ServiceError("invalid_holdings", q.message("error_holdings_duplicate", lang, asset=h.asset_id), "holdings")
        if not math.isfinite(h.amount_pln) or h.amount_pln <= 0:
            raise ServiceError("invalid_holdings", q.message("error_holdings_amount", lang, asset=h.asset_id), "holdings")
        amounts[h.asset_id] = float(h.amount_pln)
    if not amounts:
        raise ServiceError("invalid_holdings", q.message("error_holdings_empty", lang), "holdings")
    return pd.Series(amounts)


# ------------------------------------------------------------------ statistics of a weight vector
def classes_of(alloc: Allocation, meta: pd.DataFrame) -> dict[str, str]:
    cls = {a: str(meta["asset_class"].get(a, "")) for a in alloc.all_ids}
    cls.update(alloc.roles)
    return cls


def stats(w: pd.Series, alloc: Allocation, classes: dict[str, str], class_budgets: dict[str, float]) -> dict:
    """Historical, in-sample numbers of fixed weights ``w`` (indexed by ``alloc.all_ids``)."""
    w = w.reindex(alloc.all_ids).fillna(0.0)
    port = alloc.pln @ w
    n = len(port)
    vol = float(port.std(ddof=1) * math.sqrt(252))
    cagr = float((1.0 + port).prod() ** (252.0 / n) - 1.0)
    var99, es99 = hist_var_es(port, 0.99)
    rc = risk_contributions(w, alloc.cov)
    share = rc["risk_share"].clip(lower=0.0)
    total = float(share.sum())
    share = share / total if total > 0 else share
    risky = [a for a in alloc.all_ids if classes.get(a) != "cash"]
    gap = class_risk_gap(rc["risk_share"], classes, class_budgets)
    return {
        "vol": vol, "cagr": cagr, "return_per_vol": (cagr / vol) if vol > 1e-9 else None, "var99_1d": float(var99), "es99_1d": float(es99),
        "max_dd": float(max_drawdown(port)["max_dd"]), "fx_share": float(fx_variance_share(w, alloc.pln, alloc.local)),
        "equity_weight": float(sum(w[a] for a in alloc.all_ids if classes.get(a) == "equity")),
        "max_weight": float(w[risky].max()) if risky else 0.0, "n_etfs": int((w > MIN_WEIGHT).sum()),
        "top_risk_share": float(share.max()) if total > 0 else 0.0,
        "risk_bets": float(1.0 / (share ** 2).sum()) if total > 0 else 0.0,
        "_port": port, "_vol_model": float(math.sqrt(max(float(w @ alloc.cov @ w), 0.0))),
        "_gap": None if gap.empty else float(gap.max()),
    }


def metrics_out(s: dict) -> dict:
    return {k: v for k, v in s.items() if not k.startswith("_")}


def window_info(alloc: Allocation) -> tuple[str, str, float]:
    idx = alloc.pln.index
    return str(idx.min().date()), str(idx.max().date()), len(idx) / 252.0


# ------------------------------------------------------------------ the check (how to rebalance)
def _lines(rows: list[dict], lang: str, kind: str, ccy: str = "PLN") -> str:
    word = {"sell": ("Sell", "Vendi"), "buy": ("Buy", "Compra")}
    out = []
    for r in rows:
        isin = f" ({r['isin']})" if r["isin"] else ""
        amt = money(abs(r["trade_pln"] if kind != "buy_only" else r["buy_only_pln"]), ccy)
        verb = word["sell" if kind == "sell" else "buy"][0 if lang == "en" else 1]
        frm, to = ("from", "to") if lang == "en" else ("da", "a")
        tail = "" if kind == "buy_only" else f" ({frm} {r['current_weight'] * 100:.1f}% {to} {r['target_weight'] * 100:.1f}%)"
        out.append(f"{verb} {r['name']}{isin}: {amt}{tail}")
    return "\n".join(f"• {x}" for x in out)


def build_check(ctx, alloc: Allocation, target: pd.Series, amounts: pd.Series, new_cash: float, profile: Profile, lang: str,
                limit_rows, label, limit_note_fn, outside_note_fn, catalog: dict, currency: str = "PLN") -> dict:
    texts = load_check_texts()
    classes = classes_of(alloc, ctx.data.meta)
    budgets = ctx.data.spec.class_budgets
    total = float(amounts.sum())
    grand = total + new_cash
    cur_w = (amounts / total).reindex(alloc.all_ids).fillna(0.0)
    tgt = target.reindex(alloc.all_ids).fillna(0.0)
    tgt = tgt.where(tgt > MIN_WEIGHT, 0.0)
    tgt = tgt / tgt.sum()
    ids = [a for a in alloc.all_ids if cur_w[a] > 0 or tgt[a] > 0]

    cur_s, tgt_s = stats(cur_w, alloc, classes, budgets), stats(tgt, alloc, classes, budgets)
    rows_lim = limit_rows(vol=cur_s["_vol_model"], fx=cur_s["fx_share"], equity_w=cur_s["equity_weight"], max_w=cur_s["max_weight"],
                          gap=None, var99=cur_s["var99_1d"], max_dd=cur_s["max_dd"])
    limits = [{"id": r["id"], "label": label(r["id"]), "note": (texts["your_notes"][r["id"]][lang] if r["id"] in texts["your_notes"] else limit_note_fn(r["id"])) if r["status"] in ("RED", "AMBER") else None, **r}
              for r in rows_lim]
    from prm.risk.limits import worst_status
    overall = worst_status([r["status"] for r in rows_lim if r["status"] != "N/A"] or ["N/A"])

    drift = (tgt - cur_w).abs()
    max_drift = float(drift.max())
    band = float(profile.rebalance_band_pp)
    needs = max_drift > band
    turnover = float(0.5 * drift.sum())

    shortfall = {a: max(0.0, tgt[a] * grand - amounts.get(a, 0.0)) for a in ids}
    s_total = sum(shortfall.values())
    if new_cash > 0 and s_total > 0:
        scale = min(1.0, new_cash / s_total)
        buy_only = {a: shortfall[a] * scale for a in ids}
        closed = min(1.0, new_cash / s_total)
    else:
        buy_only, closed = {a: 0.0 for a in ids}, 0.0

    rows = []
    for a in ids:
        trade = float(tgt[a] * grand - amounts.get(a, 0.0))
        act = "hold"
        if needs and abs(trade) >= TINY_TRADE * grand:
            act = "buy" if trade > 0 else "sell"
        info = catalog.get(a, {})
        rows.append({"asset_id": a, "name": info.get("name", a), "isin": info.get("isin"), "asset_class": classes.get(a, ""),
                     "amount_pln": float(amounts.get(a, 0.0)), "current_weight": float(cur_w[a]), "target_weight": float(tgt[a]),
                     "action": act, "trade_pln": trade, "buy_only_pln": float(buy_only[a])})
    rows.sort(key=lambda r: -max(r["current_weight"], r["target_weight"]))

    different = any((r["current_weight"] == 0) != (r["target_weight"] == 0) for r in rows)
    decision = texts["decision"]["within"][lang] if not needs else (texts["decision"]["different"][lang] if different else texts["decision"]["needs"][lang])
    sells = [r for r in rows if r["action"] == "sell"]
    buys = [r for r in rows if r["action"] == "buy"]
    trade_lines = "\n".join(x for x in (_lines(sells, lang, "sell", currency), _lines(buys, lang, "buy", currency)) if x) if needs else (
        "Nothing to trade." if lang == "en" else "Niente da negoziare.")
    buy_rows = [r for r in rows if r["buy_only_pln"] > 0.5]
    if new_cash <= 0:
        cash_text = texts["cash"]["none"][lang]
    else:
        key = "enough" if closed >= 0.999 else "partial"
        cash_text = texts["cash"][key][lang].format(new_cash=money(new_cash, currency), closed=f"{closed * 100:.0f}%", buy_lines=_lines(buy_rows, lang, "buy_only", currency) or "–")
    expl = ctx_outside = outside_note_fn([(r["id"], r["label"], r["status"]) for r in limits])
    fx_part = ("" if currency == "EUR" else (f"The EUR/{currency} share of your swings is {cur_s['fx_share'] * 100:.0f}% (model {tgt_s['fx_share'] * 100:.0f}%). " if lang == "en" else
               f"La quota EUR/{currency} delle tue oscillazioni è {cur_s['fx_share'] * 100:.0f}% (modello {tgt_s['fx_share'] * 100:.0f}%). "))
    params = {"fx_part": fx_part, "cur_vol": f"{cur_s['vol'] * 100:.1f}%", "tgt_vol": f"{tgt_s['vol'] * 100:.1f}%", "cur_fx": f"{cur_s['fx_share'] * 100:.0f}%",
              "tgt_fx": f"{tgt_s['fx_share'] * 100:.0f}%", "cur_max_w": f"{cur_s['max_weight'] * 100:.0f}%",
              "max_weight": f"{profile.max_weight_per_etf * 100:.0f}%", "cur_equity": f"{cur_s['equity_weight'] * 100:.0f}%",
              "tgt_equity": f"{tgt_s['equity_weight'] * 100:.0f}%", "cur_outside": ctx_outside, "band": f"{band * 100:.0f}",
              "max_drift": f"{max_drift * 100:.1f}", "decision": decision, "turnover": f"{turnover * 100:.0f}%",
              "turnover_pln": money(turnover * grand, currency), "trade_lines": trade_lines, "cash_text": cash_text}
    steps = [{"id": s["id"], "title": s["title"][lang], "body": [p.format(**params) for p in s["body"][lang]]} for s in texts["check_steps"]]
    w0, w1, _ = window_info(alloc)
    return {"title": texts["check_title"][lang], "currency": currency, "total_pln": total, "new_cash_pln": float(new_cash), "window_start": w0, "window_end": w1,
            "rows": rows, "current": metrics_out(cur_s), "target": metrics_out(tgt_s), "limits": limits, "overall_status": overall,
            "turnover": turnover, "turnover_pln": float(turnover * grand), "band": band, "max_drift": max_drift,
            "needs_rebalance": bool(needs), "steps": steps, "formulas": [translate_formula(f, lang) for f in texts["formulas"]]}


# ------------------------------------------------------------------ the comparison of the methods
def build_compare(ctx, alloc: Allocation, selected: str, yours: pd.Series | None, lang: str, limit_rows, method_titles: dict) -> dict:
    texts = load_check_texts()
    classes = classes_of(alloc, ctx.data.meta)
    budgets = ctx.data.spec.class_budgets
    base = alloc.weights[selected].reindex(alloc.all_ids).fillna(0.0)
    base_s = stats(base, alloc, classes, budgets)
    years = len(alloc.pln) / 252.0
    entries = [(m, method_titles[m], alloc.weights[m].reindex(alloc.all_ids).fillna(0.0), False) for m in METHODS]
    if yours is not None:
        entries.insert(0, ("yours", {"en": "Your portfolio", "it": "Il tuo portafoglio"}[lang], yours.reindex(alloc.all_ids).fillna(0.0), True))
    rows = []
    from prm.risk.limits import worst_status
    for rid, label, w, is_yours in entries:
        s = base_s if rid == selected else stats(w, alloc, classes, budgets)
        gap = None if is_yours else s["_gap"]            # the class risk budget is a rule of the model, not of a portfolio of the user
        lim = limit_rows(vol=s["_vol_model"], fx=s["fx_share"], equity_w=s["equity_weight"], max_w=s["max_weight"], gap=gap,
                         var99=s["var99_1d"], max_dd=s["max_dd"])
        overall = worst_status([r["status"] for r in lim if r["status"] != "N/A"] or ["N/A"])
        diff = noise = None
        dist = None
        if rid != selected:
            diff = float(s["cagr"] - base_s["cagr"])
            te = float((s["_port"] - base_s["_port"]).std(ddof=1) * math.sqrt(252))
            noise = float(2.0 * te / math.sqrt(years)) if years > 0 else None
            dist = bool(noise is not None and abs(diff) > noise) if noise else False
        rows.append({"id": rid, "label": label, "is_model": rid == selected, "is_yours": is_yours, "metrics": metrics_out(s),
                     "overall_status": overall, "cagr_gap_vs_model": diff, "gap_noise": noise, "distinguishable": dist,
                     "turnover_vs_model": float(0.5 * (w - base).abs().sum())})
    w0, w1, _ = window_info(alloc)
    methods = [{"id": m, "title": method_titles[m], **{k: texts["methods"][m][k][lang] for k in ("plain", "math", "assumes", "weakness")}} for m in METHODS]
    return {"title": texts["compare_title"][lang], "window_start": w0, "window_end": w1, "years": years, "rows": rows, "methods": methods,
            "reading": list(texts["reading"][lang])}
