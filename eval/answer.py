"""The answer contract both arms end with, and how a model's text is parsed into it.

Both arms are told to finish with one JSON object:

    {"outcome": "sql" | "refuse", "sql": "<one DuckDB query>" | null, "reason": "..."}

Anything that does not parse into that is "invalid", which scores as a fail.
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass
from typing import Literal

Outcome = Literal["sql", "refuse", "invalid"]

_THINK = re.compile(r"<think>.*?</think>", re.DOTALL)


@dataclass(frozen=True)
class Answer:
    outcome: Outcome
    sql: str | None = None
    reason: str | None = None


def _json_objects(text: str) -> list[dict]:
    decoder = json.JSONDecoder()
    found = []
    i = text.find("{")
    while i != -1:
        try:
            obj, end = decoder.raw_decode(text, i)
        except json.JSONDecodeError:
            i = text.find("{", i + 1)
            continue
        if isinstance(obj, dict):
            found.append(obj)
        i = text.find("{", end)
    return found


def parse_answer(text: str) -> Answer:
    """Read the last answer-shaped JSON object, ignoring any reasoning block."""
    visible = _THINK.sub("", text or "")
    if "</think>" in visible:  # reasoning opened before the captured text
        visible = visible.rsplit("</think>", 1)[1]
    candidates = [o for o in _json_objects(visible) if "outcome" in o]
    if not candidates:
        return Answer("invalid", reason="no answer object found")
    obj = candidates[-1]
    reason = obj.get("reason") if isinstance(obj.get("reason"), str) else None
    if obj["outcome"] == "refuse":
        return Answer("refuse", reason=reason)
    if obj["outcome"] == "sql":
        sql = obj.get("sql")
        if isinstance(sql, str) and sql.strip().rstrip(";").strip():
            return Answer("sql", sql=sql.strip().rstrip(";").strip(), reason=reason)
        return Answer("invalid", reason="outcome sql without a query")
    return Answer("invalid", reason=f"unknown outcome {obj['outcome']!r}")
