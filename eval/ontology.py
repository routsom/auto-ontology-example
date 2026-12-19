"""Ontology arm: the same model, given only the question and Auto Ontology's MCP tools.

The agent loop is ordinary function calling. Each turn the model either calls
MCP tools (whose results are fed back) or writes its final message, which must
be the same JSON answer the baseline gives. The MCP server's own handshake
instructions go into the system prompt, as any MCP client would show them.
No schema, no sample rows, no definitions: what the agent knows about the data
comes through the tools.
"""

from __future__ import annotations

import asyncio
import json
import time
from collections.abc import Callable
from contextlib import AbstractAsyncContextManager, asynccontextmanager
from dataclasses import dataclass
from datetime import timedelta
from typing import Any, Protocol

from eval.arm import ArmResult
from eval.model import ChatModel
from eval.prompts import INSTRUCTIONS

MAX_TOOL_CALLS = 12
# Tool output beyond this many characters is cut before it reaches the model.
MAX_TOOL_RESULT_CHARS = 20_000
# Client-side wait for one MCP tool call. NVIDIA's MCP server gives ask_question
# 900 s (AUTO_ONTOLOGY_MCP_CHAT_TIMEOUT_S); scripts/with_mcp.sh gives the other
# tools 600 s (AUTO_ONTOLOGY_MCP_TIMEOUT_S). This waits a little longer than both.
MCP_CALL_TIMEOUT_S = 960.0

ONTOLOGY_CONTEXT = """\
You reach the database only through the Auto Ontology MCP tools listed below. \
The SQL in your final answer must be a DuckDB query over that database; when \
ask_question answered the question, use the SQL it ran. If the tools show the \
data cannot answer the question, refuse.

Instructions from the Auto Ontology MCP server:

"""

BUDGET_EXHAUSTED = (f"You have used all {MAX_TOOL_CALLS} tool calls. "
                    "Give your final JSON answer now.")


@dataclass(frozen=True)
class ToolResult:
    text: str
    is_error: bool


class ToolSession(Protocol):
    instructions: str
    tools: list[dict[str, Any]]  # MCP tool definitions: name, description, inputSchema

    async def call_tool(self, name: str, arguments: dict[str, Any]) -> ToolResult: ...


Connect = Callable[[], AbstractAsyncContextManager[ToolSession]]


def _openai_tool(tool: dict[str, Any]) -> dict[str, Any]:
    return {"type": "function", "function": {
        "name": tool["name"], "description": tool.get("description") or "",
        "parameters": tool.get("inputSchema") or {"type": "object", "properties": {}}}}


def _assistant_record(message: Any) -> dict[str, Any]:
    record: dict[str, Any] = {"role": "assistant", "content": message.content or ""}
    if message.tool_calls:
        record["tool_calls"] = [
            {"id": c.id, "type": "function",
             "function": {"name": c.function.name, "arguments": c.function.arguments}}
            for c in message.tool_calls]
    return record


class OntologyArm:
    name = "ontology"

    def __init__(self, model: ChatModel, connect: Connect,
                 describe_extra: dict[str, Any] | None = None,
                 exclude_tools: frozenset[str] = frozenset(), context_note: str = "") -> None:
        self.model = model
        self.connect = connect
        self.describe_extra = describe_extra or {}
        self.exclude_tools = exclude_tools
        self.context_note = context_note

    def describe(self) -> dict[str, Any]:
        return {**self.model.config.describe(),
                "tools": "Auto Ontology MCP, all tools except: "
                         + (", ".join(sorted(self.exclude_tools)) or "none"),
                "max_tool_calls": MAX_TOOL_CALLS, "context": "question only",
                "context_note": self.context_note, **self.describe_extra}

    def answer(self, question: str) -> ArmResult:
        return asyncio.run(self._answer(question))

    async def _answer(self, question: str) -> ArmResult:
        start = time.monotonic()
        usage = {"prompt_tokens": 0, "completion_tokens": 0, "model_calls": 0, "tool_calls": 0}
        retries = 0
        transcript: list[dict[str, Any]] = [{"role": "user", "content": question}]

        async with self.connect() as session:
            tools = [_openai_tool(t) for t in session.tools
                     if t["name"] not in self.exclude_tools]
            offered = {t["function"]["name"] for t in tools}
            note = f"{self.context_note}\n\n" if self.context_note else ""
            messages: list[dict[str, Any]] = [
                {"role": "system", "content":
                    f"{INSTRUCTIONS}\n\n{note}{ONTOLOGY_CONTEXT}{session.instructions}"},
                {"role": "user", "content": question},
            ]

            async def call_model(offer_tools: bool) -> Any:
                nonlocal retries
                response, used = await asyncio.to_thread(
                    self.model.complete, messages, tools if offer_tools else None)
                retries += used
                usage["model_calls"] += 1
                if response.usage:
                    usage["prompt_tokens"] += response.usage.prompt_tokens
                    usage["completion_tokens"] += response.usage.completion_tokens
                message = response.choices[0].message
                record = _assistant_record(message)
                messages.append(record)
                reasoning = getattr(message, "reasoning_content", None)
                transcript.append({**record, "reasoning_content": reasoning} if reasoning
                                  else record)
                return message

            message = await call_model(offer_tools=True)
            while message.tool_calls:
                for call in message.tool_calls:
                    if usage["tool_calls"] >= MAX_TOOL_CALLS:
                        result = BUDGET_EXHAUSTED  # every call id still needs a reply
                    else:
                        usage["tool_calls"] += 1
                        result = await self._run_tool(session, call, offered)
                    reply = {"role": "tool", "tool_call_id": call.id, "content": result}
                    messages.append(reply)
                    transcript.append({**reply, "name": call.function.name})
                if usage["tool_calls"] >= MAX_TOOL_CALLS:
                    messages.append({"role": "user", "content": BUDGET_EXHAUSTED})
                    transcript.append(messages[-1])
                    message = await call_model(offer_tools=False)
                    break
                message = await call_model(offer_tools=True)

        return ArmResult(text=message.content or "", transcript=transcript, usage=usage,
                         latency_s=time.monotonic() - start, retries=retries)

    @staticmethod
    async def _run_tool(session: ToolSession, call: Any, offered: set[str]) -> str:
        """Run one tool call. Every call the model makes counts against the budget,
        including ones rejected here, so a model repeating a bad call still stops."""
        if call.function.name not in offered:
            return f"Error: tool {call.function.name!r} is not available here."
        try:
            arguments = json.loads(call.function.arguments or "{}")
            if not isinstance(arguments, dict):
                raise ValueError("not an object")
        except ValueError as exc:
            return f"Error: the tool arguments were not a JSON object ({exc}). Try again."
        result = await session.call_tool(call.function.name, arguments)
        text = result.text
        if len(text) > MAX_TOOL_RESULT_CHARS:
            text = text[:MAX_TOOL_RESULT_CHARS] + "\n[output truncated]"
        return f"Error: {text}" if result.is_error else text


# --- The real MCP connection --------------------------------------------------------------


class _McpSession:
    def __init__(self, session: Any, instructions: str, tools: list[dict[str, Any]]) -> None:
        self._session = session
        self.instructions = instructions
        self.tools = tools

    async def call_tool(self, name: str, arguments: dict[str, Any]) -> ToolResult:
        try:
            result = await self._session.call_tool(
                name, arguments, read_timeout_seconds=timedelta(seconds=MCP_CALL_TIMEOUT_S))
        except Exception as exc:  # a protocol-level failure is shown to the agent
            return ToolResult(text=f"{type(exc).__name__}: {exc}", is_error=True)
        parts = [c.text for c in result.content if getattr(c, "type", None) == "text"]
        if not parts and result.structuredContent is not None:
            parts = [json.dumps(result.structuredContent)]
        return ToolResult(text="\n".join(parts), is_error=bool(result.isError))


def mcp_connector(url: str, token: Callable[[], str]) -> Connect:
    """Open one MCP session per question, authenticated with a fresh OAuth token."""

    @asynccontextmanager
    async def connect():
        from mcp import ClientSession
        from mcp.client.streamable_http import streamablehttp_client

        headers = {"Authorization": f"Bearer {token()}"}
        async with (streamablehttp_client(url, headers=headers, timeout=60,
                                          sse_read_timeout=MCP_CALL_TIMEOUT_S)
                    as (read, write, _),
                    ClientSession(read, write) as session):
            init = await session.initialize()
            listed = await session.list_tools()
            tools = [{"name": t.name, "description": t.description,
                      "inputSchema": t.inputSchema} for t in listed.tools]
            yield _McpSession(session, init.instructions or "", tools)

    return connect
