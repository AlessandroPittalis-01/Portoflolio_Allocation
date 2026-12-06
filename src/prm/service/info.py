"""Texts of the info buttons (config/info.yaml), in every language.

Two kinds of topic:
* ``decision`` (default): what it is, pros, assumptions, cons - for a choice (method, profile, question).
* ``definition``: what it is, how to read it, watch out - for a thing shown on screen (a measure, a table column).
Every topic belongs to a category, used by the glossary page.
"""

from __future__ import annotations

from pathlib import Path

import yaml

from prm.config import REPO_ROOT

DEFAULT_INFO_PATH = REPO_ROOT / "config" / "info.yaml"
KIND_FIELDS = {"decision": ("pros", "assumptions", "cons"), "definition": ("read", "watch")}
FIELDS = KIND_FIELDS["decision"]  # kept for older callers
CATEGORIES = ("modules", "risk_measures", "strategies", "profiles", "limits", "questionnaire", "concepts")
# a limit id in the answer -> topic id (the question "equity_cap" and the limit "equity_cap" are different things)
LIMIT_TOPIC = {"equity_cap": "equity_weight"}


def _kind(t: dict) -> str:
    return t.get("kind", "decision")


def load_info(path: Path | str = DEFAULT_INFO_PATH, languages=("en", "it")) -> dict:
    raw = yaml.safe_load(Path(path).read_text(encoding="utf-8"))
    topics = (raw or {}).get("topics")
    if not isinstance(topics, dict) or not topics:
        raise ValueError("info.yaml: 'topics' must be a non-empty mapping")
    for tid, t in topics.items():
        if _kind(t) not in KIND_FIELDS:
            raise ValueError(f"info.yaml: topic '{tid}' has unknown kind '{_kind(t)}'")
        if t.get("category") not in CATEGORIES:
            raise ValueError(f"info.yaml: topic '{tid}' has unknown category '{t.get('category')}'")
        for lang in languages:
            for key in ("title", "what"):
                if not str((t.get(key) or {}).get(lang, "")).strip():
                    raise ValueError(f"info.yaml: topic '{tid}' lacks {key} in '{lang}'")
            for key in KIND_FIELDS[_kind(t)]:
                items = (t.get(key) or {}).get(lang)
                if not items or not all(str(i).strip() for i in items):
                    raise ValueError(f"info.yaml: topic '{tid}' needs at least one {key} item in '{lang}'")
    return topics


def info_for(topics: dict, lang: str) -> dict:
    """Body of GET /v1/info: ``{topic_id: {kind, category, title, what, <fields of the kind>}}`` in one language."""
    out = {}
    for tid, t in topics.items():
        fields = KIND_FIELDS[_kind(t)]
        out[tid] = {"kind": _kind(t), "category": t["category"], "title": t["title"][lang], "what": t["what"][lang],
                    **{k: list(t[k][lang]) for k in fields}}
    return out
