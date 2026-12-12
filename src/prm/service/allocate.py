"""One request -> one allocation answer. No web code, no data download: the data frames are injected.

Flow: validate answers -> profile (mapping.py) -> prm.allocation.build.allocate -> risk numbers -> limits -> localized text.
Only results leave this function (weights, risk numbers, limits): never prices or returns (docs/WEB_DESIGN.md, section 2).
"""

from __future__ import annotations

import math
import uuid
from dataclasses import dataclass, field
from statistics import NormalDist

import pandas as pd

from prm.allocation.build import Allocation, AllocationError, allocate, solve_equity_budget
from prm.allocation.spec import PortfolioSpec
from prm.allocation.targeting import portfolio_vol
from prm.config import DEFAULT_EUR_PROFILES_PATH, Profile, load_profiles
from prm.risk.contributions import fx_variance_share, risk_contributions
from prm.risk.limits import DEFAULT_LIMITS_PATH, Limit, evaluate, load_limits, worst_status
from prm.risk.metrics import hist_var_es, max_drawdown
from prm.risk.monitor import class_risk_gap
from prm.service.check import build_check, build_compare, validate_holdings
from prm.service.errors import ServiceError
from prm.service.explain import (
    load_explanation, load_theory, limit_basis, limit_note, outside_note, render as render_explanation, render_theory,
)
from prm.service.info import load_info
from prm.fx.hedge import daily_net_carry, hedge_ratios, hedge_site, hedged_pln_returns
from prm.service.mapping import _pct, Mapped, Note, map_answers
from prm.service.questionnaire import Questionnaire, describe, load_questionnaire, validate_answers
from prm.service.schemas import (
    SCHEMA_VERSION, AllocateRequest, AllocateResponse, CheckOut, CompareOut, ExplanationOut, LimitBasisOut, LimitOut, TheoryOut, ProfileOut, QuestionnaireOut, RiskOut, WeightOut,
)

NOTICE_ID = "edu-v1"
MIN_WEIGHT = 0.0005            # weights below 0.05% are not shown (they round to zero)
FX_WARN_SHARE = 0.30
FX_REF_VOL = 0.15              # the FX limit is a share of this reference volatility (typical equity portfolio), see IPS decision 52


def fx_bound(cap: float, target_vol: float) -> float:
    """Upper bound of the FX share of variance: the tolerance ``cap`` is a share of a 15% volatility, so a calmer
    portfolio (where the same currency noise weighs more) is allowed a larger share. cap=0.30, target 9% -> 50%."""
    return min(1.0, cap * FX_REF_VOL / target_vol)


@dataclass
class EngineData:
    """Everything the engine needs, already loaded (a snapshot, later; synthetic frames in the tests)."""

    pln: pd.DataFrame
    local: pd.DataFrame
    meta: pd.DataFrame
    spec: PortfolioSpec
    as_of: str | None = None
    is_demo: bool = False                                        # synthetic data: the answer says so
    catalog: dict[str, dict] = field(default_factory=dict)      # asset id -> {"name": ..., "isin": ...}
    usdpln: pd.Series | None = None                              # daily simple return of PLN per 1 USD (None = no USD view possible)


@dataclass
class ServiceContext:
    data: EngineData
    questionnaire: Questionnaire
    anchors: dict[str, Profile]
    limits: dict[str, Limit]

    @classmethod
    def from_config(cls, data: EngineData, questionnaire_path=None, profiles_path=DEFAULT_EUR_PROFILES_PATH,
                    limits_path=DEFAULT_LIMITS_PATH) -> "ServiceContext":
        q = load_questionnaire(questionnaire_path) if questionnaire_path else load_questionnaire()
        anchors = load_profiles(profiles_path)
        missing = [n for n in q.rank_profiles if n not in anchors]
        if missing:
            raise ValueError(f"profiles missing from the profiles file: {missing}")
        return cls(data, q, anchors, load_limits(limits_path))


def questionnaire_for(ctx: ServiceContext, level: str, language: str) -> QuestionnaireOut:
    """Body of GET /v1/questionnaire?level=...&language=..."""
    return QuestionnaireOut(**describe(ctx.questionnaire, level, language))


def _render(q: Questionnaire, notes: list[Note], lang: str, ccy: str = "PLN") -> list[str]:
    out = []
    for code, params in notes:
        params = {"ccy": ccy, **params}
        if "question" in params:                        # a question id becomes its short label
            params["question"] = q.short(params["question"], lang)
        if "profile" in params:                         # a profile name becomes its word in the language
            params["profile"] = q.message(f"profile_{params['profile']}", lang)
        out.append(q.message(code, lang, **params))
    return out


def _how_to(q: Questionnaire, profile: Profile, lang: str) -> list[str]:
    params = {"band": f"{profile.rebalance_band_pp * 100:.0f}", "dd_alert": f"{abs(profile.dd_alert):.0%}",
              "dd_review": f"{abs(profile.dd_review):.0%}"}
    return [node[lang].format(**params) for node in q.raw["how_to"]]


def _round_weights(w: pd.Series, digits: int = 3) -> pd.Series:
    """Round to ``digits`` decimals and give the rounding residual to the largest weight, so that they add up to 1."""
    r = w.round(digits)
    r.loc[r.idxmax()] += round(1.0 - r.sum(), digits)
    return r


def _limit_rows(ctx: ServiceContext, profile: Profile, *, vol, fx, equity_w, max_w, gap, var99, max_dd, fx_cap=None, currency="PLN") -> list[dict]:
    L = ctx.limits
    z = NormalDist().inv_cdf(0.99)
    half = (L["portfolio_vol"].upper - L["portfolio_vol"].lower) / 2           # same width as the owner's 8-10% band
    var_upper = z * profile.target_vol / math.sqrt(252)                         # Gaussian VaR 99% of a portfolio at the target
    rows = [
        ("portfolio_vol", vol, profile.target_vol - half, profile.target_vol + half, L["portfolio_vol"].amber_margin),
        ("fx_share", fx, None, fx_bound(fx_cap if fx_cap is not None else L["fx_share"].upper, profile.target_vol), L["fx_share"].amber_margin),
        ("equity_cap", equity_w, None, profile.equity_cap, 0.03),
        ("max_weight", max_w, None, profile.max_weight_per_etf, 0.03),
        ("class_risk_share", gap, None, L["class_risk_share"].upper, L["class_risk_share"].amber_margin),
        ("var99_1d", var99, None, var_upper, L["var99_1d"].amber_margin),
        ("max_dd", max_dd, profile.dd_review, None, L["worst_hypothetical"].amber_margin),
    ]
    # NOTE: the owner's accepted exception on the FX share (IPS decision 45) is personal and is NOT shown to site users.
    if currency == "EUR":                                                      # no currency risk to limit
        rows = [r for r in rows if r[0] != "fx_share"]
    out = []
    for i, v, lo, up, m in rows:
        status = evaluate(v, lo, up, m)
        if i == "portfolio_vol" and lo is not None and v < lo and status == "RED":
            status = "AMBER"                                                   # calmer than the target is a gap to the target, not a danger
        out.append({"id": i, "value": v, "lower": lo, "upper": up, "status": status})
    return out


def _method_title(method: str, lang: str) -> str:
    return _topics()[method]["title"][lang]


_TOPICS: dict = {}


def _topics() -> dict:
    if not _TOPICS:
        _TOPICS.update(load_info())
    return _TOPICS


def _params(profile: Profile, fx_cap: float | None, currency: str, raw: dict, *, lang: str, method: str, vol: float, fx: float, var99: float,
            es99: float, max_dd: float, equity_w: float, max_w: float, k: float, overall: str, n_assets: int,
            outside: str, rc_example: str) -> dict:
    p = lambda x, d=1: f"{x * 100:.{d}f}%"
    overall_word = {"GREEN": "OK", "AMBER": "Watch" if lang == "en" else "Attenzione", "RED": "Outside" if lang == "en" else "Fuori limite"}.get(overall, "n/a")
    params = {
        "profile": ({"prudent": "prudent", "balanced": "balanced", "dynamic": "dynamic", "custom": "custom"} if lang == "en" else
                    {"prudent": "prudente", "balanced": "bilanciato", "dynamic": "dinamico", "custom": "personalizzato"})[profile.name],
        "target_vol": p(profile.target_vol), "equity_cap": p(profile.equity_cap, 0), "max_weight": p(profile.max_weight_per_etf, 0),
        "dd_alert": p(abs(profile.dd_alert), 0), "dd_review": p(abs(profile.dd_review), 0), "fx_cap": p(fx_cap, 0) if fx_cap is not None else "–",
        "method": _method_title(method, lang), "n_assets": str(n_assets), "k": p(k, 0), "vol": p(vol), "fx": p(fx, 0),
        "var": p(var99, 2), "es": p(es99, 2), "max_dd": p(max_dd, 0), "equity_w": p(equity_w, 0), "top_weight": p(max_w, 0),
        "overall": overall_word, "outside_note": outside, "rc_example": rc_example, "ccy": currency,
    }
    params["pair"] = f"EUR/{currency}"
    texts = raw["currency_texts"][currency.lower()]
    for key, t in texts.items():
        params[key] = t[lang].format(cap=params["fx_cap"], fx=params["fx"])
    return params


def _limit_basis(q: Questionnaire, raw: dict, mapped: Mapped, level: str, profile: Profile, rows: list[dict], lang: str, params: dict,
                 currency: str, ctx: ServiceContext, budgets: dict) -> list[LimitBasisOut]:
    """Bound + rule + reason of each limit, and the answers that set it (IPS decision 52)."""
    p = lambda x, d=0: f"{x * 100:.{d}f}%"
    row = {r["id"]: r for r in rows}
    names = q.rank_profiles
    binding = [n["question"] for code, n in mapped.why if code == "why_rank" and n["profile"] == names[mapped.rank]]
    if any(code == "why_needs_money" for code, _ in mapped.why):
        binding.append("needs_money_within_3y")
    answers = ", ".join(q.short(i, lang) for i in dict.fromkeys(binding)) or "–"
    words_p = ({"prudent": "prudent", "balanced": "balanced", "dynamic": "dynamic"} if lang == "en" else
               {"prudent": "prudente", "balanced": "bilanciato", "dynamic": "dinamico"})
    prof_word = words_p[names[mapped.rank]] if level == "expert" else params["profile"]
    D = raw["limit_basis_drivers"]
    profile_driver = (D["profile_expert"][lang].format(profile=prof_word) if level == "expert"
                      else D["profile"][lang].format(profile=prof_word, answers=answers))
    base_cap = mapped.fx_cap if mapped.fx_cap is not None else ctx.limits["fx_share"].upper
    tol = p(base_cap)
    fx_driver = D["fx_pln"][lang].format(tolerance=tol, ccy=currency)
    drivers = {i: profile_driver for i in ("portfolio_vol", "equity_cap", "max_weight", "var99_1d", "max_dd")}
    drivers.update(fx_share=fx_driver, class_risk_share=D["fixed"][lang])
    words = {"equity": ("shares", "azioni"), "bond": ("bonds", "obbligazioni"), "real": ("gold and real assets", "oro e beni reali")}
    budget_text = ", ".join(f"{words.get(k, (k, k))[0 if lang == 'en' else 1]} {p(v)}" for k, v in budgets.items())
    pr = row["portfolio_vol"]
    extra = {"vol_lo": p(pr["lower"], 1), "vol_hi": p(pr["upper"], 1), "half": p((pr["upper"] - pr["lower"]) / 2, 1),
             "tolerance": tol, "budgets": budget_text, "var_bound": p(row["var99_1d"]["upper"], 2),
             "dd_review": p(abs(profile.dd_review)), "dd_alert": p(abs(profile.dd_alert))}
    return [LimitBasisOut(**x) for x in limit_basis(raw, rows, drivers, {**params, **extra}, lang)]


def usd_returns(pln: pd.DataFrame, usdpln: pd.Series) -> pd.DataFrame:
    """Returns of the same ETFs for an investor who counts in USD: (1 + r_pln) / (1 + r_USDPLN) - 1.
    A PLN return is the product of the asset return and the PLN price of its currency; dividing by the PLN price of the dollar
    leaves the dollar value. Days without a dollar rate are dropped (never filled with a made-up zero)."""
    rate = usdpln.reindex(pln.index)
    ok = rate.notna()
    return (1.0 + pln[ok]).div(1.0 + rate[ok], axis=0) - 1.0


def _all_quoted_in_eur(data: EngineData) -> bool:
    """True when every ETF with returns in the data is quoted in EUR (then the EUR returns are the 'local' ones).
    Unselected candidates in ``meta`` do not count; an unknown currency counts as not EUR."""
    if "currency" not in data.meta.columns:
        return False
    cur = data.meta["currency"].reindex(data.pln.columns)
    return bool((cur.fillna("").astype(str).str.upper() == "EUR").all())


def base_returns(data: EngineData, wanted: str, hedge: bool = False) -> tuple[str, pd.DataFrame, str | None]:
    """(currency really used, returns in that currency, warning id when the wanted currency was not possible).

    ``hedge``: the exchange-rate risk between the EUR ETFs and a non-EUR currency is removed by the model of
    ``prm.fx.hedge`` (ratios and cost of fx_hedge.yaml, block ``site``); it has no effect in EUR."""
    currency, base, warn = _unhedged_returns(data, wanted)
    if hedge and currency != "EUR":
        cfg = hedge_site()
        ratios = hedge_ratios(data.meta, cfg["ratios"], base.columns)
        base = hedged_pln_returns(base, data.local, ratios, daily_net_carry(cfg["carry_annual"], cfg["cost_annual"]))
    return currency, base, warn


def _unhedged_returns(data: EngineData, wanted: str) -> tuple[str, pd.DataFrame, str | None]:
    if wanted == "EUR":
        if _all_quoted_in_eur(data):
            return "EUR", data.local, None                                      # EUR returns: no exchange rate in the numbers
        return "PLN", data.pln, "warn_currency_fallback"
    if wanted == "USD":
        if data.usdpln is not None:
            return "USD", usd_returns(data.pln, data.usdpln), None              # dollar view of the same ETFs
        return "PLN", data.pln, "warn_currency_fallback_usd"
    return wanted, data.pln, None


def allocate_request(ctx: ServiceContext, request: AllocateRequest) -> AllocateResponse:
    """The whole calculation for one request. Raises ServiceError (bad answers, allocation not possible)."""
    q, data, lang = ctx.questionnaire, ctx.data, request.language
    answers = validate_answers(q, request.level, request.answers, lang)
    mapped: Mapped = map_answers(q, request.level, answers, ctx.anchors, request.options.currency)
    profile = mapped.profile

    amounts = validate_holdings(ctx, request.holdings, lang) if request.holdings else None
    currency, base, currency_fallback = base_returns(data, mapped.currency, mapped.hedge)
    extra = tuple(amounts.index) if amounts is not None else ()
    try:
        # IPS decisions 36 and 56: the equity risk budget is the smallest one whose final volatility reaches THIS profile's target
        # (covariances only, no returns); the budgets of the other classes keep their proportion.
        spec, equity_budget, budget_status = solve_equity_budget(base, data.local, data.meta, data.spec, profile, data.spec.covariance,
                                                                 extra_ids=extra, min_window=500)
        alloc: Allocation = allocate(base, data.local, data.meta, spec, profile, spec.covariance, min_window=500, extra_ids=extra)
    except AllocationError as exc:
        raise ServiceError("allocation_failed", q.message("error_allocation", lang, detail=str(exc))) from exc

    planned = float(data.spec.class_budgets["equity"])
    budget_notes: list[Note] = []
    if budget_status == "solved":
        budget_notes.append(("why_equity_budget", {"base": _pct(planned, 0), "solved": _pct(equity_budget, 0)}))
    elif budget_status == "unreachable":
        budget_notes.append(("why_equity_budget_unreachable", {"solved": _pct(equity_budget, 0)}))
    method = request.options.method
    w = alloc.weights[method]
    pln, local, cov = alloc.pln, alloc.local, alloc.cov          # 'pln' = the returns in the investor's currency (name kept)
    port = pln @ w
    rc = risk_contributions(w, cov)
    var99, es99 = hist_var_es(port, 0.99)
    max_dd = max_drawdown(port)["max_dd"]
    k, target_status = alloc.status[method]
    classes = alloc.roles
    equity_w = float(sum(w[a] for a in alloc.ids if classes[a] == "equity"))
    max_w = float(w[alloc.risky_ids].max())
    gap = class_risk_gap(rc["risk_share"], classes, spec.class_budgets)
    vol = portfolio_vol(w, cov)
    fx = fx_variance_share(w, pln, local)

    shown = w[w > MIN_WEIGHT]
    rounded = _round_weights(shown / shown.sum())
    weights = [WeightOut(asset_id=a, name=data.catalog.get(a, {}).get("name", a), isin=data.catalog.get(a, {}).get("isin"),
                         asset_class=classes[a], weight=float(rounded[a]))
               for a in rounded.sort_values(ascending=False).index]

    rows = _limit_rows(ctx, profile, vol=vol, fx=fx, equity_w=equity_w, max_w=max_w,
                       gap=None if gap.empty else float(gap.max()), var99=var99, max_dd=max_dd, fx_cap=mapped.fx_cap, currency=currency)
    expl_raw = load_explanation()
    limits = [LimitOut(label=q.message(f"limit_{r['id']}", lang, ccy=currency), note=limit_note(expl_raw, r["id"], lang) if r["status"] in ("RED", "AMBER") else None, **r)
              for r in rows]

    warn: list[Note] = [("warn_demo", {})] if data.is_demo else []
    warn += mapped.warnings
    if target_status == "below_target":
        warn.append(("warn_below_target", {}))
    elif target_status == "above_floor":
        warn.append(("warn_above_floor", {}))
    if alloc.missing_classes:
        warn.append(("warn_missing_classes", {"classes": ", ".join(alloc.missing_classes)}))
    fx_upper = fx_bound(mapped.fx_cap if mapped.fx_cap is not None else ctx.limits["fx_share"].upper, profile.target_vol)
    if currency_fallback:
        warn.append((currency_fallback, {}))
    if mapped.hedge and currency != "EUR":
        warn.append(("warn_fx_hedge_model", {"ccy": currency}))
    if currency != "EUR" and fx > fx_upper:
        warn.append(("warn_fx_limit", {"fx": f"{fx * 100:.0f}%", "cap": f"{fx_upper * 100:.0f}%"}))
    elif currency != "EUR" and fx > FX_WARN_SHARE:
        warn.append(("warn_fx", {}))
    warn.append(("warn_insample", {}))

    overall = worst_status([r["status"] for r in rows])
    fx_limit = None if currency == "EUR" else fx_upper
    share = {a: float(rc.loc[a, "risk_share"]) for a in rounded.index}
    top = sorted(rounded.index, key=lambda a: -share[a])[:3]
    word = ("weight", "risk share") if lang == "en" else ("peso", "quota di rischio")
    rc_example = "; ".join(f"{data.catalog.get(a, {}).get('name', a)}: {word[0]} {rounded[a] * 100:.0f}% → {word[1]} {share[a] * 100:.0f}%" for a in top)
    outside = outside_note(expl_raw, [(r["id"], l.label, r["status"]) for r, l in zip(rows, limits)], lang)
    params = _params(profile, fx_limit, currency, expl_raw, lang=lang, method=method, vol=vol, fx=fx, var99=var99, es99=es99, max_dd=max_dd,
                     equity_w=equity_w, max_w=max_w, k=float(k), overall=overall, n_assets=len(rounded), outside=outside, rc_example=rc_example)
    explanation = render_explanation(expl_raw, request.options.explain_level or request.level, lang, method, params, target_status)
    theory = TheoryOut(**render_theory(load_theory(), lang, params, target_status, expl_raw)) if request.options.theory else None
    limit_rows = lambda **kw: _limit_rows(ctx, profile, fx_cap=mapped.fx_cap, currency=currency, **kw)
    basis = _limit_basis(q, expl_raw, mapped, request.level, profile, rows, lang, params, currency, ctx, spec.class_budgets)
    check = comparison = None
    if amounts is not None:
        check = CheckOut(**build_check(ctx, alloc, alloc.weights[method], amounts, request.new_cash_pln, profile, lang, limit_rows,
                                       lambda i: q.message(f"limit_{i}", lang, ccy=currency), lambda i: limit_note(expl_raw, i, lang),
                                       lambda rows_: outside_note(expl_raw, rows_, lang), data.catalog, currency))
    if request.options.compare:
        yours = (amounts / amounts.sum()) if amounts is not None else None
        comparison = CompareOut(**build_compare(ctx, alloc, method, yours, lang, limit_rows,
                                                {m: _method_title(m, lang) for m in alloc.weights}))
    return AllocateResponse(
        schema_version=SCHEMA_VERSION, request_id=uuid.uuid4().hex,
        data_as_of=data.as_of or str(pln.index.max().date()), currency=currency, language=lang, level=request.level, method=method,
        profile=ProfileOut(name=profile.name, target_vol=profile.target_vol, equity_cap=profile.equity_cap,
                           max_weight_per_etf=profile.max_weight_per_etf, dd_alert=profile.dd_alert, dd_review=profile.dd_review, fx_cap=fx_limit,
                           why=_render(q, mapped.why + budget_notes, lang, currency)),
        weights=weights,
        risk=RiskOut(vol_model=vol, fx_share=fx, var99_1d=var99, es99_1d=es99, max_dd_insample=max_dd,
                     risk_shares={a: float(rc.loc[a, "risk_share"]) for a in rounded.index}, risky_share=float(k),
                     target_status=target_status),
        limits=limits, limit_basis=basis, limit_basis_title=expl_raw['limit_basis_title'][lang], limit_basis_intro=expl_raw['limit_basis_intro'][lang], overall_status=overall, explanation=ExplanationOut(**explanation), theory=theory, check=check, comparison=comparison,
        warnings=_render(q, warn, lang, currency), how_to=_how_to(q, profile, lang), is_demo=data.is_demo, disclaimer_id=NOTICE_ID, disclaimer=q.notice(NOTICE_ID, lang),
    )
