"""Schema-only arm: the question plus a schema dump, one model call, no tools."""

from __future__ import annotations

import time
from pathlib import Path
from typing import Any

from eval.arm import ArmResult
from eval.model import ChatModel
from eval.prompts import SAMPLE_ROWS, baseline_system_prompt


class BaselineArm:
    name = "baseline"

    def __init__(self, model: ChatModel, db_path: Path) -> None:
        self.model = model
        self.system_prompt = baseline_system_prompt(db_path)

    def describe(self) -> dict[str, Any]:
        return {**self.model.config.describe(), "tools": None,
                "context": f"schema DDL + first {SAMPLE_ROWS} rows per table"}

    def answer(self, question: str) -> ArmResult:
        messages: list[dict[str, Any]] = [
            {"role": "system", "content": self.system_prompt},
            {"role": "user", "content": question},
        ]
        start = time.monotonic()
        response, retries = self.model.complete(messages)
        latency = time.monotonic() - start
        message = response.choices[0].message
        reply: dict[str, Any] = {"role": "assistant", "content": message.content or ""}
        reasoning = getattr(message, "reasoning_content", None)
        if reasoning:
            reply["reasoning_content"] = reasoning
        usage = response.usage
        return ArmResult(
            text=message.content or "",
            transcript=[{"role": "user", "content": question}, reply],
            usage={"prompt_tokens": usage.prompt_tokens,
                   "completion_tokens": usage.completion_tokens} if usage else {},
            latency_s=latency,
            retries=retries,
        )
