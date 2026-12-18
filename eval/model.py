"""The model under test, resolved exactly the way Auto Ontology resolves it.

Auto Ontology's REASONING role reads ``REASONING_<FIELD>``, then
``DEFAULT_MODELS_<FIELD>``, then a legacy name (see
``vendor/auto-ontology/auto_ontology/utils/model_config.py``). Reading the same
variables from the same ``.env`` keeps the baseline, the ontology arm's outer
agent and Auto Ontology's own reasoning model on one model. Unlike Auto
Ontology, there are no built-in defaults here: a missing value is an error.

Sampling matches Auto Ontology's ChatNVIDIA client: temperature 0.0,
max_tokens 8192, no extra reasoning flags.
"""

from __future__ import annotations

import os
import sys
import time
from dataclasses import dataclass
from typing import Any

import openai

ROLE = "REASONING"
TEMPERATURE = 0.0
MAX_TOKENS = 8192
REQUEST_TIMEOUT_S = 600.0
RETRY_DELAYS_S = (5, 15, 45, 90, 180)

_LEGACY = {"API_KEY": "NVIDIA_API_KEY", "ENDPOINT": "BASE_URL", "MODEL": "MODEL_NAME"}
_RETRYABLE = (openai.APIConnectionError, openai.APITimeoutError, openai.RateLimitError,
              openai.InternalServerError)


def _resolve(field: str) -> str:
    value = (os.environ.get(f"{ROLE}_{field}") or os.environ.get(f"DEFAULT_MODELS_{field}")
             or os.environ.get(_LEGACY[field], ""))
    if not value or "your-api-key-here" in value:
        raise RuntimeError(f"Set {ROLE}_{field} or DEFAULT_MODELS_{field} in .env")
    return value


@dataclass(frozen=True)
class ModelConfig:
    endpoint: str
    model: str
    api_key: str

    @classmethod
    def from_env(cls) -> ModelConfig:
        return cls(_resolve("ENDPOINT"), _resolve("MODEL"), _resolve("API_KEY"))

    def describe(self) -> dict[str, Any]:
        return {"endpoint": self.endpoint, "model": self.model, "temperature": TEMPERATURE,
                "max_tokens": MAX_TOKENS}


class ChatModel:
    def __init__(self, config: ModelConfig) -> None:
        self.config = config
        self._client = openai.OpenAI(base_url=config.endpoint, api_key=config.api_key,
                                     timeout=REQUEST_TIMEOUT_S, max_retries=0)

    def complete(self, messages: list[dict[str, Any]],
                 tools: list[dict[str, Any]] | None = None) -> tuple[Any, int]:
        """One chat completion. Returns (response, transport retries used)."""
        kwargs: dict[str, Any] = {"model": self.config.model, "messages": messages,
                                  "temperature": TEMPERATURE, "max_tokens": MAX_TOKENS}
        if tools:
            kwargs["tools"] = tools
        for attempt, delay in enumerate((*RETRY_DELAYS_S, None)):
            try:
                return self._client.chat.completions.create(**kwargs), attempt
            except _RETRYABLE as exc:
                if delay is None:
                    raise
                print(f"  retry in {delay}s after {type(exc).__name__}", file=sys.stderr)
                time.sleep(delay)
        raise AssertionError("unreachable")
