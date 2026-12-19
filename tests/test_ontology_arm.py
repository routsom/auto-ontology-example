"""The ontology arm's agent loop: the model calls MCP tools, then answers.

The model and the MCP session are fakes. What is tested is the loop's contract:
tool calls reach the session with their arguments, results go back to the
model, the final message is the answer, and the tool budget is enforced.
"""

import json
from types import SimpleNamespace
from typing import Any

from eval.ontology import MAX_TOOL_CALLS, OntologyArm, ToolResult


def _message(content: str | None = None, tool_calls: list[tuple[str, str, dict]] | None = None):
    calls = [SimpleNamespace(id=cid, type="function",
                             function=SimpleNamespace(name=name, arguments=json.dumps(args)))
             for cid, name, args in (tool_calls or [])]
    return SimpleNamespace(content=content, tool_calls=calls or None, reasoning_content=None)


def _response(message):
    return SimpleNamespace(choices=[SimpleNamespace(message=message)],
                           usage=SimpleNamespace(prompt_tokens=10, completion_tokens=5))


class FakeModel:
    def __init__(self, messages: list) -> None:
        self.replies = list(messages)
        self.seen: list[list[dict[str, Any]]] = []
        self.tools_offered: list[Any] = []
        self.config = SimpleNamespace(describe=lambda: {"model": "fake"})

    def complete(self, messages, tools=None):
        self.seen.append([dict(m) for m in messages])
        self.tools_offered.append(tools)
        return _response(self.replies.pop(0)), 0


class FakeSession:
    instructions = "Use ask_question for answers."
    tools = [{"name": "ask_question", "description": "Ask.",
              "inputSchema": {"type": "object", "properties": {"question": {"type": "string"}},
                              "required": ["question"]}}]

    def __init__(self) -> None:
        self.calls: list[tuple[str, dict]] = []

    async def call_tool(self, name: str, arguments: dict) -> ToolResult:
        self.calls.append((name, arguments))
        return ToolResult(text='{"sql": "SELECT 1", "rows": [{"x": 1}]}', is_error=False)


def _arm(model: FakeModel, session: FakeSession) -> OntologyArm:
    class Connector:
        def __call__(self):
            return self

        async def __aenter__(self):
            return session

        async def __aexit__(self, *exc):
            return False

    return OntologyArm(model, connect=Connector())


FINAL = '{"outcome": "sql", "sql": "SELECT 1", "reason": "from ask_question"}'


def test_tool_call_reaches_session_and_result_goes_back_to_model() -> None:
    model = FakeModel([
        _message(tool_calls=[("c1", "ask_question", {"question": "Revenue in June 2026?"})]),
        _message(content=FINAL),
    ])
    session = FakeSession()
    result = _arm(model, session).answer("Revenue in June 2026?")

    assert session.calls == [("ask_question", {"question": "Revenue in June 2026?"})]
    tool_reply = model.seen[1][-1]
    assert tool_reply["role"] == "tool" and tool_reply["tool_call_id"] == "c1"
    assert "SELECT 1" in tool_reply["content"]
    assert result.text == FINAL
    assert result.usage == {"prompt_tokens": 20, "completion_tokens": 10, "model_calls": 2,
                            "tool_calls": 1}


def test_agent_sees_only_question_and_server_instructions_not_the_schema() -> None:
    model = FakeModel([_message(content=FINAL)])
    _arm(model, FakeSession()).answer("How many accounts?")

    system, user = model.seen[0]
    assert user == {"role": "user", "content": "How many accounts?"}
    assert "Use ask_question for answers." in system["content"]
    assert "CREATE TABLE" not in system["content"]
    offered = model.tools_offered[0]
    assert [t["function"]["name"] for t in offered] == ["ask_question"]
    assert offered[0]["function"]["parameters"]["required"] == ["question"]


def test_tool_budget_forces_a_final_answer_without_tools() -> None:
    looping = [_message(tool_calls=[(f"c{i}", "ask_question", {"question": "q"})])
               for i in range(MAX_TOOL_CALLS)]
    model = FakeModel([*looping, _message(content=FINAL)])
    session = FakeSession()
    result = _arm(model, session).answer("q")

    assert len(session.calls) == MAX_TOOL_CALLS
    assert model.tools_offered[-1] is None  # the last call offers no tools
    assert result.text == FINAL


def test_tool_error_is_shown_to_the_model_not_raised() -> None:
    class FailingSession(FakeSession):
        async def call_tool(self, name, arguments):
            self.calls.append((name, arguments))
            return ToolResult(text="Auto Ontology agent failed: boom", is_error=True)

    model = FakeModel([
        _message(tool_calls=[("c1", "ask_question", {"question": "q"})]),
        _message(content='{"outcome": "refuse", "sql": null, "reason": "tool failed"}'),
    ])
    result = _arm(model, FailingSession()).answer("q")

    assert "boom" in model.seen[1][-1]["content"]
    assert "refuse" in result.text


def test_malformed_tool_arguments_are_reported_to_the_model() -> None:
    bad = SimpleNamespace(id="c1", type="function",
                          function=SimpleNamespace(name="ask_question", arguments="{not json"))
    model = FakeModel([
        SimpleNamespace(content=None, tool_calls=[bad], reasoning_content=None),
        _message(content=FINAL),
    ])
    session = FakeSession()
    _arm(model, session).answer("q")

    assert session.calls == []
    assert "arguments" in model.seen[1][-1]["content"]


def test_excluded_tools_are_not_offered_or_callable() -> None:
    class TwoToolSession(FakeSession):
        tools = [*FakeSession.tools,
                 {"name": "check_readiness", "description": "Ready?", "inputSchema": {}}]

    model = FakeModel([
        _message(tool_calls=[("c1", "check_readiness", {})]),
        _message(content=FINAL),
    ])
    session = TwoToolSession()
    arm = _arm(model, session)
    arm.exclude_tools = frozenset({"check_readiness"})
    arm.answer("q")

    assert [t["function"]["name"] for t in model.tools_offered[0]] == ["ask_question"]
    assert session.calls == []
    assert "not available" in model.seen[1][-1]["content"]


def test_calls_to_unavailable_tools_count_against_the_budget() -> None:
    looping = [_message(tool_calls=[(f"c{i}", "drop_table", {})]) for i in range(MAX_TOOL_CALLS)]
    model = FakeModel([*looping, _message(content=FINAL)])
    session = FakeSession()
    result = _arm(model, session).answer("q")

    assert session.calls == []
    assert model.tools_offered[-1] is None
    assert result.text == FINAL
    assert result.usage["tool_calls"] == MAX_TOOL_CALLS


def test_one_turn_cannot_run_more_tools_than_the_budget() -> None:
    burst = [(f"c{i}", "ask_question", {"question": "q"}) for i in range(MAX_TOOL_CALLS + 3)]
    model = FakeModel([_message(tool_calls=burst), _message(content=FINAL)])
    session = FakeSession()
    result = _arm(model, session).answer("q")

    assert len(session.calls) == MAX_TOOL_CALLS
    replies = [m for m in model.seen[1] if m["role"] == "tool"]
    assert len(replies) == MAX_TOOL_CALLS + 3  # every call id still gets a reply
    assert "all" in replies[-1]["content"] and "tool calls" in replies[-1]["content"]
    assert result.text == FINAL
