"""The final explanation of a result: how the portfolio was built, at three levels and in two languages.

Texts live in ``config/explanation.yaml``; this module only checks them and fills the placeholders with the numbers of
the result. Nothing here computes risk.
"""

from __future__ import annotations

import string
from functools import lru_cache
from pathlib import Path

import yaml

from prm.config import REPO_ROOT

DEFAULT_EXPLANATION_PATH = REPO_ROOT / "config" / "explanation.yaml"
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
