"""What an eval arm is: something that answers one question in natural language."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Protocol


@dataclass(frozen=True)
class ArmResult:
    text: str  # the model's final message, parsed by eval.answer.parse_answer
    transcript: list[dict[str, Any]]  # every message and tool call, for the record
    usage: dict[str, int] = field(default_factory=dict)  # summed token counts
    latency_s: float = 0.0
    retries: int = 0  # transport retries (rate limits, 5xx), not model attempts


class Arm(Protocol):
    name: str

    def describe(self) -> dict[str, Any]:
        """Settings recorded in run.json. Must not contain secrets."""
        ...

    def answer(self, question: str) -> ArmResult: ...
