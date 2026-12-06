"""Texts of the info buttons (config/info.yaml): what it is, pros, assumptions, cons, in every language."""

from __future__ import annotations

from pathlib import Path

import yaml

from prm.config import REPO_ROOT

DEFAULT_INFO_PATH = REPO_ROOT / "config" / "info.yaml"
FIELDS = ("pros", "assumptions", "cons")
# a limit id in the answer -> topic id (the question "equity_cap" and the limit "equity_cap" are different things)
LIMIT_TOPIC = {"equity_cap": "equity_weight"}


def load_info(path: Path | str = DEFAULT_INFO_PATH, languages=("en", "it")) -> dict:
    raw = yaml.safe_load(Path(path).read_text(encoding="utf-8"))
    topics = (raw or {}).get("topics")
    if not isinstance(topics, dict) or not topics:
        raise ValueError("info.yaml: 'topics' must be a non-empty mapping")
    for tid, t in topics.items():
        for lang in languages:
            for key in ("title", "what"):
                if not str((t.get(key) or {}).get(lang, "")).strip():
                    raise ValueError(f"info.yaml: topic '{tid}' lacks {key} in '{lang}'")
            for key in FIELDS:
                items = (t.get(key) or {}).get(lang)
                if not items or not all(str(i).strip() for i in items):
                    raise ValueError(f"info.yaml: topic '{tid}' needs at least one {key} item in '{lang}'")
    return topics


def info_for(topics: dict, lang: str) -> dict:
    """Body of GET /v1/info: ``{topic_id: {title, what, pros, assumptions, cons}}`` in one language."""
    return {tid: {"title": t["title"][lang], "what": t["what"][lang], **{k: list(t[k][lang]) for k in FIELDS}}
            for tid, t in topics.items()}
