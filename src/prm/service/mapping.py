"""Answers -> Profile. The most prudent answer wins; an expert's numbers are translated and bounded.

beginner / intermediate: every answer gives a rank (0 prudent, 1 balanced, 2 dynamic); the final profile is the
    LOWEST rank, and "money needed within 3 years" forces rank 0.
expert: the investor states a 1-day VaR 99%, a drawdown that triggers a review and optional caps.
    annual volatility target = min( VaR x sqrt(252) / z99 ,  |drawdown| / dd_to_vol_ratio )          (VaR -> vol: normal approximation)
    then bounded by: the ceiling of the horizon / liquidity rank, the hard cap of the site and the floor reachable in PLN.
Only numbers of config/questionnaire.yaml and config/profiles.yaml are used: nothing is tuned on results.
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from statistics import NormalDist

from prm.config import Profile
from prm.config import _validate as validate_profile
from prm.service.questionnaire import Questionnaire

from prm.fx.hedge import hedge_site

Note = tuple[str, dict]          # (message code, parameters); rendered later in the user's language


@dataclass(frozen=True)
class Mapped:
    profile: Profile
    rank: int                    # rank of the ceiling (0 prudent .. 2 dynamic)
    why: list[Note]
    warnings: list[Note]
    fx_cap: float | None = None  # limit on the EUR/PLN share chosen by the investor (None = default of limits.yaml)
    currency: str = "PLN"        # currency in which the investor measures the money (EUR = no currency risk)
    hedge: bool = False          # the investor asked to remove the exchange-rate risk (only meaningful when currency is not EUR)


def _pct(x: float, digits: int = 1) -> str:
    return f"{x * 100:.{digits}f}%"


def band_rank(value: float, bands: list[dict]) -> int:
    """Rank of a numeric answer: first matching band (``lt`` strictly below, ``le`` up to and including, none = else)."""
    for b in bands:
        if "lt" in b and value < b["lt"]:
            return int(b["rank"])
        if "le" in b and value <= b["le"]:
            return int(b["rank"])
        if "lt" not in b and "le" not in b:
            return int(b["rank"])
    raise ValueError("bands must end with a band without a bound")


def var_to_vol(var_1d: float, level: float) -> float:
    """Annual volatility whose 1-day normal VaR at ``level`` equals ``var_1d`` (zero mean): vol = VaR x sqrt(252) / z."""
    z = NormalDist().inv_cdf(level)
    return var_1d * math.sqrt(252) / z


def _ranks(q: Questionnaire, level: str, a: dict) -> tuple[list[int], list[Note]]:
    """Ranks given by the answers that carry one, with the notes that explain them."""
    ranks: list[int] = []
    why: list[Note] = []
    names = q.rank_profiles
    for qid, spec in q.questions_for(level).items():
        if qid not in a:
            continue
        if spec["type"] == "choice":
            opt = next(o for o in spec["options"] if o["id"] == a[qid])
            if "rank" not in opt:                       # e.g. the currency question: it sets a limit, not a rank
                continue
            r = int(opt["rank"])
        elif "bands" in spec:
            r = band_rank(a[qid], spec["bands"])
        else:
            continue
        ranks.append(r)
        why.append(("why_rank", {"question": qid, "profile": names[r]}))
    if a.get("needs_money_within_3y"):
        ranks.append(0)
        why.append(("why_needs_money", {}))
    return ranks, why


def _currency(q: Questionnaire, level: str, a: dict, default: str) -> tuple[str, bool, list[Note]]:
    """Currency of the numbers and whether to remove the exchange-rate risk, from the two optional answers.

    No answer = ``default`` (the API option, EUR on the site) and no hedge. A 'remove' answer with EUR as currency is
    not used and says so (the ETFs are priced in EUR: nothing to hedge)."""
    spec = q.questions_for(level)
    currency = default
    if "base_currency" in a and "base_currency" in spec:
        currency = next(o["ccy"] for o in spec["base_currency"]["options"] if o["id"] == a["base_currency"])
    asked = "fx_hedge" in a and "fx_hedge" in spec and next(o["hedge"] for o in spec["fx_hedge"]["options"] if o["id"] == a["fx_hedge"])
    if asked and currency == "EUR":
        return currency, False, [("warn_fx_hedge_eur", {})]
    if asked:
        cfg = hedge_site()
        return currency, True, [("why_fx_hedge", {"ccy": currency, "cost": _pct(cfg["cost_annual"], 2)})]
    return currency, False, []


def map_answers(q: Questionnaire, level: str, answers: dict, anchors: dict[str, Profile], currency: str = "EUR") -> Mapped:
    """``answers`` must already be validated (``validate_answers``)."""
    names = q.rank_profiles
    ranks, why = _ranks(q, level, answers)
    rank = min(ranks)
    ceiling = anchors[names[rank]]
    currency, hedge, currency_notes = _currency(q, level, answers, currency)
    why.append((f"why_currency_{currency.lower()}", {}))
    why += [n for n in currency_notes if n[0].startswith("why_")]
    warnings0 = [n for n in currency_notes if n[0].startswith("warn_")]
    fx_cap = None                                                   # no question sets it any more: the default of limits.yaml applies when a non-EUR view is asked
    if level != "expert":
        why.append(("why_most_prudent", {"profile": names[rank]}))
        return Mapped(ceiling, rank, why, warnings0, fx_cap, currency, hedge)

    p = q.expert
    warnings: list[Note] = list(warnings0)
    vol_var = var_to_vol(answers["var99_1d_tolerance"], p["var_level"])
    dd = float(answers["max_drawdown_tolerance"])
    vol_dd = abs(dd) / p["dd_to_vol_ratio"]
    why.append(("why_expert_var", {"var": _pct(answers["var99_1d_tolerance"], 2), "vol": _pct(vol_var)}))
    why.append(("why_expert_dd", {"dd": _pct(dd, 0), "vol": _pct(vol_dd), "ratio": p["dd_to_vol_ratio"]}))
    why.append(("why_expert_ceiling", {"profile": names[rank], "vol": _pct(ceiling.target_vol), "equity": _pct(ceiling.equity_cap, 0)}))

    requested = min(vol_var, vol_dd)
    vol = requested
    if vol > p["vol_hard_cap"]:
        vol = p["vol_hard_cap"]
        warnings.append(("warn_hard_cap", {"cap": _pct(vol), "requested": _pct(requested)}))
    if vol > ceiling.target_vol:
        vol = ceiling.target_vol
        warnings.append(("warn_vol_capped", {"cap": _pct(vol), "requested": _pct(requested)}))
    floor = p["vol_floor_eur"] if currency == "EUR" else p["vol_floor"]
    if vol < floor:
        warnings.append(("warn_vol_floor", {"floor": _pct(floor), "requested": _pct(requested), "ccy": currency}))
        vol = floor

    asked_equity = answers.get("equity_cap", ceiling.equity_cap)
    equity = min(asked_equity, ceiling.equity_cap, p["equity_hard_cap"])
    if equity < asked_equity:
        warnings.append(("warn_equity_capped", {"cap": _pct(equity, 0), "requested": _pct(asked_equity, 0)}))

    profile = Profile(
        name="custom", target_vol=round(vol, 4), dd_alert=round(p["alert_ratio"] * dd, 3), dd_review=dd,
        max_weight_per_etf=float(answers.get("max_weight_per_etf", p["default_max_weight_per_etf"])),
        equity_cap=round(float(equity), 4), rebalance_band_pp=ceiling.rebalance_band_pp, stop_contributing_dd=dd,
    )
    validate_profile(profile)
    return Mapped(profile, rank, why, warnings, fx_cap, currency, hedge)
