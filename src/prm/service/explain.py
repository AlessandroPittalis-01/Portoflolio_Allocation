"""The final explanation of a result: how the portfolio was built, at three levels and in two languages.

Texts live in ``config/explanation.yaml``; this module only checks them and fills the placeholders with the numbers of
the result. Nothing here computes risk.
"""

from __future__ import annotations

import re
import string
from functools import lru_cache
from pathlib import Path

import yaml

from prm.config import REPO_ROOT

DEFAULT_EXPLANATION_PATH = REPO_ROOT / "config" / "explanation.yaml"
DEFAULT_THEORY_PATH = REPO_ROOT / "config" / "theory.yaml"
LIMIT_IDS = ("portfolio_vol", "fx_share", "equity_cap", "max_weight", "class_risk_share", "var99_1d", "max_dd")
LEVELS = ("beginner", "intermediate", "expert")
LANGS = ("en", "it")


def _fields(text: str) -> set[str]:
    return {f for _, f, _, _ in string.Formatter().parse(text) if f}


def _check(raw: dict) -> None:
    for key in ("title", "steps", "methods", "target_notes"):
        if key not in raw:
            raise ValueError(f"explanation.yaml: missing '{key}'")
    for lang in LANGS:
        if not raw["title"].get(lang):
            raise ValueError(f"explanation.yaml: title lacks '{lang}'")
    for step in raw["steps"]:
        for lvl in LEVELS:
            for lang in LANGS:
                paras = (step["body"].get(lvl) or {}).get(lang)
                if not paras or not all(str(p).strip() for p in paras):
                    raise ValueError(f"explanation.yaml: step '{step['id']}' lacks text for {lvl}/{lang}")
        for lang in LANGS:
            if not step["title"].get(lang):
                raise ValueError(f"explanation.yaml: step '{step['id']}' lacks a title in '{lang}'")
    for mid, m in raw["methods"].items():
        for part in ("idea", "formula", "detail"):
            for lang in LANGS:
                if not str((m.get(part) or {}).get(lang, "")).strip():
                    raise ValueError(f"explanation.yaml: method '{mid}' lacks {part} in '{lang}'")
    for lid in LIMIT_IDS:
        for lang in LANGS:
            if not str(raw.get("limit_causes", {}).get(lid, {}).get(lang, "")).strip():
                raise ValueError(f"explanation.yaml: limit cause '{lid}' lacks '{lang}'")
    for lid in LIMIT_IDS:
        for part in ("rule", "why"):
            for lang in LANGS:
                if not str(raw.get("limit_basis", {}).get(lid, {}).get(part, {}).get(lang, "")).strip():
                    raise ValueError(f"explanation.yaml: limit_basis.{lid}.{part} lacks '{lang}'")
    for ccy in ("pln", "eur", "usd"):
        for key in ("ccy_sentence", "fx_limit_text", "fx_clause", "cash_fx_clause", "fx_weak", "theory_ccy", "fx_reason"):
            for lang in LANGS:
                if lang not in raw.get("currency_texts", {}).get(ccy, {}).get(key, {}):
                    raise ValueError(f"explanation.yaml: currency_texts.{ccy}.{key} lacks '{lang}'")
    for key in ("outside_intro", "all_inside", "limit_basis_title", "limit_basis_intro"):
        for lang in LANGS:
            if not raw.get(key, {}).get(lang):
                raise ValueError(f"explanation.yaml: '{key}' lacks '{lang}'")
    for note in ("on_target", "below_target", "above_floor"):
        for lang in LANGS:
            if not raw["target_notes"].get(note, {}).get(lang):
                raise ValueError(f"explanation.yaml: target note '{note}' lacks '{lang}'")


@lru_cache(maxsize=4)
def _load(path: str) -> dict:
    raw = yaml.safe_load(Path(path).read_text(encoding="utf-8"))
    _check(raw)
    return raw


def load_explanation(path: Path | str = DEFAULT_EXPLANATION_PATH) -> dict:
    return _load(str(path))


def placeholders(raw: dict) -> set[str]:
    """Every placeholder used in the steps (used by a test: each must be supplied by allocate_request)."""
    found: set[str] = set()
    for step in raw["steps"]:
        for lvl in step["body"].values():
            for paras in lvl.values():
                for p in paras:
                    found |= _fields(p)
    return found


def render(raw: dict, level: str, lang: str, method: str, params: dict[str, str], target_status: str) -> dict:
    """``{level, title, steps: [{id, title, body: [paragraph, ...]}]}`` for one level and one language."""
    m = raw["methods"][method]
    values = dict(params)
    values.update(m_idea=m["idea"][lang], m_formula=m["formula"][lang], m_detail=m["detail"][lang],
                  target_note=raw["target_notes"][target_status][lang])
    steps = []
    for step in raw["steps"]:
        # the method texts contain no placeholder of their own; fill the step first, then nothing is formatted twice
        body = [p.format(**values) for p in step["body"][level][lang]]
        steps.append({"id": step["id"], "title": step["title"][lang], "body": body})
    return {"level": level, "title": raw["title"][lang], "steps": steps}


def limit_basis(raw: dict, rows: list[dict], drivers: dict[str, str], params: dict[str, str], lang: str) -> list[dict]:
    """One entry per limit shown: rule + reason filled with the numbers of this profile, and the answers that set it."""
    out = []
    for r in rows:
        t = raw["limit_basis"][r["id"]]
        out.append({"id": r["id"], "rule": t["rule"][lang].format(**params), "why": t["why"][lang].format(**params), "driver": drivers[r["id"]]})
    return out


def limit_note(raw: dict, limit_id: str, lang: str) -> str:
    """Why a limit can be outside (plain words), for the result page and the explanation."""
    return raw["limit_causes"][limit_id][lang]


def outside_note(raw: dict, rows: list[tuple[str, str, str]], lang: str) -> str:
    """``rows`` = [(limit id, label, status)]: one sentence block for the limits that are not GREEN."""
    bad = [(i, lab) for i, lab, status in rows if status in ("RED", "AMBER")]
    if not bad:
        return raw["all_inside"][lang]
    return raw["outside_intro"][lang] + " " + " ".join(f"{lab}: {limit_note(raw, i, lang)}" for i, lab in bad)


# ---------------------------------------------------------------- theory: the mathematics step by step
def _check_theory(raw: dict) -> None:
    for key in ("title", "intro", "steps"):
        if key not in raw:
            raise ValueError(f"theory.yaml: missing '{key}'")
    for lang in LANGS:
        if not raw["title"].get(lang) or not raw["intro"].get(lang):
            raise ValueError(f"theory.yaml: title / intro lack '{lang}'")
    for s in raw["steps"]:
        for lang in LANGS:
            if not s["title"].get(lang) or not s["words"].get(lang) or not all(str(w).strip() for w in s["words"][lang]):
                raise ValueError(f"theory.yaml: step '{s['id']}' lacks title or words in '{lang}'")
            if s.get("example") and not s["example"].get(lang):
                raise ValueError(f"theory.yaml: step '{s['id']}' lacks the example in '{lang}'")
        if not isinstance(s.get("formulas"), list):
            raise ValueError(f"theory.yaml: step '{s['id']}' needs a list of formulas")


@lru_cache(maxsize=2)
def _load_theory(path: str) -> dict:
    raw = yaml.safe_load(Path(path).read_text(encoding="utf-8"))
    _check_theory(raw)
    return raw


def load_theory(path: Path | str = DEFAULT_THEORY_PATH) -> dict:
    return _load_theory(str(path))


FORMULA_WORDS_PATH = REPO_ROOT / "config" / "formula_words.yaml"


@lru_cache(maxsize=1)
def _formula_words() -> dict:
    return (yaml.safe_load(FORMULA_WORDS_PATH.read_text(encoding="utf-8")) or {})


def translate_formula(latex: str, lang: str) -> str:
    """Swap the English words inside \\text{...} for ``lang`` (English stays as written). Symbols are never touched."""
    table = _formula_words().get(lang)
    if not table:
        return latex
    return re.sub(r"\\text\{([^{}]*)\}", lambda m: "\\text{" + table.get(m.group(1), m.group(1)) + "}", latex)


def theory_placeholders(raw: dict) -> set[str]:
    found: set[str] = set()
    for s in raw["steps"]:
        for lang in LANGS:
            for w in s["words"][lang]:
                found |= _fields(w)
            if s.get("example"):
                found |= _fields(s["example"][lang])
    return found


def render_theory(raw: dict, lang: str, params: dict[str, str], target_status: str, notes: dict) -> dict:
    values = dict(params)
    values["target_note"] = notes["target_notes"][target_status][lang]
    steps = []
    for s in raw["steps"]:
        steps.append({"id": s["id"], "title": s["title"][lang], "words": [w.format(**values) for w in s["words"][lang]],
                      "formulas": [translate_formula(f, lang) for f in s["formulas"]], "example": s["example"][lang].format(**values) if s.get("example") else None})
    return {"title": raw["title"][lang], "intro": raw["intro"][lang][0] if isinstance(raw["intro"][lang], list) else raw["intro"][lang], "steps": steps}
