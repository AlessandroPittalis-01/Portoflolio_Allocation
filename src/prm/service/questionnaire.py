"""Adaptive, bilingual questionnaire: loading, description for the UI, validation of the answers.

The definitions live in ``config/questionnaire.yaml``. Nothing here decides a profile (see ``mapping.py``).
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

import yaml

from prm.config import REPO_ROOT
from prm.service.errors import ServiceError

DEFAULT_QUESTIONNAIRE_PATH = REPO_ROOT / "config" / "questionnaire.yaml"
LEVELS = ("beginner", "intermediate", "expert")
TYPES = ("integer", "number", "boolean", "choice")


@dataclass(frozen=True)
class Questionnaire:
    raw: dict

    # ---- texts -----------------------------------------------------------------------------------
    @property
    def languages(self) -> list[str]:
        return list(self.raw["languages"])

    def text(self, node: dict, lang: str) -> str:
        return str(node[lang])

    def message(self, code: str, lang: str, **params) -> str:
        if "ccy" in params:
            params.setdefault("pair", f"EUR/{params['ccy']}")          # the exchange rate the investor is exposed to
        return self.raw["messages"][code][lang].format(**params)

    def notice(self, notice_id: str, lang: str) -> str:
        return " ".join(str(self.raw["notices"][notice_id][lang]).split())

    def short(self, qid: str, lang: str) -> str:
        return self.text(self.raw["questions"][qid]["short"], lang)

    # ---- structure -------------------------------------------------------------------------------
    @property
    def questions(self) -> dict[str, dict]:
        return self.raw["questions"]

    def questions_for(self, level: str) -> dict[str, dict]:
        return {qid: q for qid, q in self.questions.items() if level in q["levels"]}

    @property
    def rank_profiles(self) -> list[str]:
        return list(self.raw["rank_profiles"])

    @property
    def expert(self) -> dict:
        return self.raw["expert"]


def _check(raw: dict) -> None:
    for key in ("version", "languages", "rank_profiles", "expert", "questions", "levels", "notices", "messages", "how_to"):
        if key not in raw:
            raise ValueError(f"questionnaire.yaml: missing '{key}'")
    langs = raw["languages"]

    def need_langs(node, where):
        if not isinstance(node, dict) or any(not str(node.get(lang, "")).strip() for lang in langs):
            raise ValueError(f"questionnaire.yaml: {where} needs a text for every language {langs}")

    for level in LEVELS:
        if level not in raw["levels"]:
            raise ValueError(f"questionnaire.yaml: level '{level}' missing")
        need_langs(raw["levels"][level]["label"], f"levels.{level}.label")
        need_langs(raw["levels"][level]["description"], f"levels.{level}.description")
    for i, node in enumerate(raw["how_to"]):
        need_langs(node, f"how_to[{i}]")
    for nid, node in raw["notices"].items():
        need_langs(node, f"notices.{nid}")
    for code, node in raw["messages"].items():
        need_langs(node, f"messages.{code}")
    for qid, q in raw["questions"].items():
        if q.get("type") not in TYPES:
            raise ValueError(f"questionnaire.yaml: question '{qid}' has type {q.get('type')!r}, expected one of {TYPES}")
        if not q.get("levels") or set(q["levels"]) - set(LEVELS):
            raise ValueError(f"questionnaire.yaml: question '{qid}' has wrong levels")
        for field in ("text", "short"):
            need_langs(q.get(field), f"questions.{qid}.{field}")
        if "help" in q:
            need_langs(q["help"], f"questions.{qid}.help")
        need_langs(q.get("explain"), f"questions.{qid}.explain")          # every question explains which limit it sets
        if "explain_expert" in q:
            need_langs(q["explain_expert"], f"questions.{qid}.explain_expert")
        if q["type"] == "choice":
            opts = q.get("options") or []
            if len(opts) < 2 or len({o["id"] for o in opts}) != len(opts):
                raise ValueError(f"questionnaire.yaml: question '{qid}' needs at least 2 options with different ids")
            for o in opts:
                need_langs(o["text"], f"questions.{qid}.options.{o['id']}.text")
                if "rank" not in o and "fx_cap" not in o and "ccy" not in o and "hedge" not in o:
                    raise ValueError(f"questionnaire.yaml: option '{o['id']}' of '{qid}' needs a rank, an fx_cap, a ccy or a hedge flag")
                if "rank" in o and o["rank"] not in range(len(raw["rank_profiles"])):
                    raise ValueError(f"questionnaire.yaml: option '{o['id']}' of '{qid}' needs a rank in 0..{len(raw['rank_profiles']) - 1}")
                if "fx_cap" in o and not 0 < o["fx_cap"] < 1:
                    raise ValueError(f"questionnaire.yaml: option '{o['id']}' of '{qid}' has fx_cap outside (0, 1)")
        if q["type"] in ("integer", "number") and ("min" not in q or "max" not in q or q["min"] >= q["max"]):
            raise ValueError(f"questionnaire.yaml: question '{qid}' needs min < max")


def load_questionnaire(path: Path | str = DEFAULT_QUESTIONNAIRE_PATH) -> Questionnaire:
    raw = yaml.safe_load(Path(path).read_text(encoding="utf-8"))
    if not isinstance(raw, dict):
        raise ValueError("questionnaire.yaml must be a mapping")
    _check(raw)
    return Questionnaire(raw)


def describe(q: Questionnaire, level: str, lang: str) -> dict:
    """What the UI needs to draw the questionnaire of one level in one language (GET /v1/questionnaire)."""
    _need_language(q, lang)
    if level not in LEVELS:
        raise ServiceError("invalid_field", f"level must be one of {list(LEVELS)}", "level")
    out = []
    for qid, spec in q.questions_for(level).items():
        item = {"id": qid, "type": spec["type"], "required": bool(spec.get("required", True)), "text": q.text(spec["text"], lang),
                "help": q.text(spec["help"], lang) if "help" in spec else None,
                "explain": q.text(spec["explain_expert"] if level == "expert" and "explain_expert" in spec else spec["explain"], lang), "unit": spec.get("unit"),
                "min": spec.get("min"), "max": spec.get("max"), "options": None,
                "default": spec.get("default"), "show_if": spec.get("show_if")}
        if spec["type"] == "choice":
            item["options"] = [{"id": o["id"], "text": q.text(o["text"], lang)} for o in spec["options"]]
        out.append(item)
    levels = [{"id": lv, "label": q.text(q.raw["levels"][lv]["label"], lang), "description": q.text(q.raw["levels"][lv]["description"], lang)}
              for lv in LEVELS]
    return {"version": q.raw["version"], "level": level, "language": lang, "levels": levels, "questions": out,
            "notice_id": "edu-v1", "notice": q.notice("edu-v1", lang)}


def _need_language(q: Questionnaire, lang: str) -> None:
    if lang not in q.languages:
        raise ServiceError("invalid_field", f"language must be one of {q.languages}", "language")


def validate_answers(q: Questionnaire, level: str, answers: dict, lang: str) -> dict:
    """Check the answers of one level against the definitions; return them cleaned (right types). Raises ServiceError."""
    _need_language(q, lang)
    spec = q.questions_for(level)

    def err(code, field, **params):
        return ServiceError(code, q.message(f"error_{code}", lang, field=field, **params), field)

    for field in answers:
        if field not in spec:
            raise err("unknown_field", field)
    clean: dict = {}
    for qid, s in spec.items():
        if qid not in answers or answers[qid] is None:
            if s.get("required", True):
                raise err("missing_field", qid)
            continue
        v, kind = answers[qid], s["type"]
        if kind == "boolean":
            if not isinstance(v, bool):
                raise err("type", qid, expected="true / false")
        elif kind == "choice":
            ids = [o["id"] for o in s["options"]]
            if v not in ids:
                raise err("option", qid, options=", ".join(ids))
        else:
            if isinstance(v, bool) or not isinstance(v, (int, float)):
                raise err("type", qid, expected="integer" if kind == "integer" else "number")
            if kind == "integer":
                if isinstance(v, float) and not v.is_integer():
                    raise err("type", qid, expected="integer")
                v = int(v)
            if v != v or not s["min"] <= v <= s["max"]:          # v != v catches NaN
                raise err("range", qid, low=s["min"], high=s["max"])
        clean[qid] = v
    return clean
