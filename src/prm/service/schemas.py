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
    theory: bool = False                        # also return the mathematics step by step
    explain_level: Level | None = None          # level of the final explanation; default = the level of the questionnaire


class AllocateRequest(_Strict):
    schema_version: Literal["1"]
    level: Literal["beginner", "intermediate", "expert"]
    language: Literal["en", "it"] = "en"
    answers: dict[str, bool | int | float | str] = Field(default_factory=dict)
    options: Options = Field(default_factory=Options)


class ProfileOut(BaseModel):
    name: str
    target_vol: float
    equity_cap: float
    max_weight_per_etf: float
    dd_alert: float
    dd_review: float
    fx_cap: float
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


class ExplanationStep(BaseModel):
    id: str
    title: str
    body: list[str]            # paragraphs


class ExplanationOut(BaseModel):
    level: Level
    title: str
    steps: list[ExplanationStep]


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
