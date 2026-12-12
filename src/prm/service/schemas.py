"""JSON contract v1 (pydantic). The same models will generate the OpenAPI documentation of the API."""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

SCHEMA_VERSION = "1"
Method = Literal["equal_weight", "inverse_vol", "risk_parity", "risk_budget", "min_variance", "hrp"]
Status = Literal["GREEN", "AMBER", "RED", "N/A"]


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid")


Level = Literal["beginner", "intermediate", "expert"]


class Options(_Strict):
    method: Method = "risk_budget"
    compare: bool = False                       # also return the comparison of the allocation methods
    theory: bool = False                        # also return the mathematics step by step
    currency: Literal["EUR", "PLN", "USD"] = "EUR"   # currency of the numbers; the site always uses EUR (IPS decision 54)
    explain_level: Level | None = None          # level of the final explanation; default = the level of the questionnaire


class Holding(_Strict):
    asset_id: str = Field(min_length=1, max_length=64)
    amount_pln: float = Field(gt=0, le=1e12)


class AllocateRequest(_Strict):
    schema_version: Literal["1"]
    level: Literal["beginner", "intermediate", "expert"]
    language: Literal["en", "it"] = "en"
    answers: dict[str, bool | int | float | str] = Field(default_factory=dict)
    options: Options = Field(default_factory=Options)
    holdings: list[Holding] | None = Field(default=None, max_length=20)     # a portfolio the user already has (stateless: not stored)
    new_cash_pln: float = Field(default=0.0, ge=0, le=1e12)                 # new money available for rebalancing


class ProfileOut(BaseModel):
    name: str
    target_vol: float
    equity_cap: float
    max_weight_per_etf: float
    dd_alert: float
    dd_review: float
    fx_cap: float | None = None
    why: list[str]


class WeightOut(BaseModel):
    asset_id: str
    name: str
    isin: str | None
    asset_class: str
    weight: float


class RiskOut(BaseModel):
    vol_model: float
    fx_share: float
    var99_1d: float
    es99_1d: float
    max_dd_insample: float
    risk_shares: dict[str, float]
    risky_share: float
    target_status: str


class LimitOut(BaseModel):
    id: str
    label: str
    value: float | None
    lower: float | None
    upper: float | None
    status: Status
    note: str | None = None    # why the limit can be outside (only when it is not GREEN)


class LimitBasisOut(BaseModel):
    id: str
    rule: str          # the bound and how it is derived from the answers
    why: str           # what the limit protects against
    driver: str        # which answers set it


class ExplanationStep(BaseModel):
    id: str
    title: str
    body: list[str]            # paragraphs


class ExplanationOut(BaseModel):
    level: Level
    title: str
    steps: list[ExplanationStep]


class MetricsOut(BaseModel):
    vol: float                  # historical annual volatility of the daily portfolio return
    cagr: float                 # compound annual growth rate over the shared window (in-sample)
    return_per_vol: float | None
    var99_1d: float
    es99_1d: float
    max_dd: float
    fx_share: float
    equity_weight: float
    max_weight: float           # largest ETF (cash-like excluded)
    n_etfs: int
    top_risk_share: float       # largest share of risk carried by one ETF
    risk_bets: float            # effective number of risk bets, 1 / sum(share^2)


class CheckRow(BaseModel):
    asset_id: str
    name: str
    isin: str | None
    asset_class: str
    amount_pln: float
    current_weight: float
    target_weight: float
    action: Literal["buy", "sell", "hold"]
    trade_pln: float            # full rebalance: > 0 buy, < 0 sell
    buy_only_pln: float         # only with new money


class CheckOut(BaseModel):
    title: str
    total_pln: float
    currency: str = "PLN"
    new_cash_pln: float
    window_start: str
    window_end: str
    rows: list[CheckRow]
    current: MetricsOut
    target: MetricsOut
    limits: list[LimitOut]
    overall_status: Status
    turnover: float
    turnover_pln: float
    band: float
    max_drift: float
    needs_rebalance: bool
    steps: list[ExplanationStep]
    formulas: list[str]


class CompareRow(BaseModel):
    id: str                     # a method id or "yours"
    label: str
    is_model: bool              # the method used for the model portfolio
    is_yours: bool
    metrics: MetricsOut
    overall_status: Status
    cagr_gap_vs_model: float | None
    gap_noise: float | None     # two standard errors of the gap
    distinguishable: bool | None
    turnover_vs_model: float


class MethodMath(BaseModel):
    id: str
    title: str
    plain: str
    math: str
    assumes: str
    weakness: str


class CompareOut(BaseModel):
    title: str
    window_start: str
    window_end: str
    years: float
    rows: list[CompareRow]
    methods: list[MethodMath]
    reading: list[str]


class TheoryStep(BaseModel):
    id: str
    title: str
    words: list[str]
    formulas: list[str]
    example: str | None


class TheoryOut(BaseModel):
    title: str
    intro: str
    steps: list[TheoryStep]


class AllocateResponse(BaseModel):
    schema_version: Literal["1"]
    request_id: str
    data_as_of: str | None
    limit_basis: list[LimitBasisOut] = []
    limit_basis_title: str = ""
    limit_basis_intro: str = ""
    currency: str = "PLN"
    language: Literal["en", "it"]
    level: str
    method: Method
    profile: ProfileOut
    weights: list[WeightOut]
    risk: RiskOut
    limits: list[LimitOut]
    overall_status: Status
    warnings: list[str]
    how_to: list[str]
    explanation: ExplanationOut
    theory: TheoryOut | None = None
    check: CheckOut | None = None
    comparison: CompareOut | None = None
    is_demo: bool
    disclaimer_id: str
    disclaimer: str


class OptionOut(BaseModel):
    id: str
    text: str


class QuestionOut(BaseModel):
    id: str
    type: Literal["integer", "number", "boolean", "choice"]
    required: bool
    text: str
    help: str | None
    explain: str
    unit: str | None
    min: float | None
    max: float | None
    options: list[OptionOut] | None
    default: str | None = None                         # option preselected on the page (optional choice questions)
    show_if: dict[str, list[str]] | None = None        # shown only when these answers match, e.g. {"base_currency": ["pln", "usd"]}


class LevelOut(BaseModel):
    id: str
    label: str
    description: str


class QuestionnaireOut(BaseModel):
    version: str
    level: str
    language: str
    levels: list[LevelOut]
    questions: list[QuestionOut]
    notice_id: str
    notice: str
