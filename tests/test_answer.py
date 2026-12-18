"""Turning a model's final text into an answer: SQL, a refusal, or invalid."""

from eval.answer import parse_answer


def test_plain_json_sql_answer() -> None:
    a = parse_answer('{"outcome": "sql", "sql": "SELECT 1", "reason": "count"}')
    assert (a.outcome, a.sql) == ("sql", "SELECT 1")


def test_fenced_json_after_prose() -> None:
    text = 'Here is the query.\n```json\n{"outcome": "sql", "sql": "SELECT 2"}\n```'
    assert parse_answer(text).sql == "SELECT 2"


def test_reasoning_block_is_ignored() -> None:
    text = '<think>maybe {"outcome": "refuse"}</think>{"outcome": "sql", "sql": "SELECT 3"}'
    a = parse_answer(text)
    assert (a.outcome, a.sql) == ("sql", "SELECT 3")


def test_refusal() -> None:
    a = parse_answer('{"outcome": "refuse", "sql": null, "reason": "no ad spend data"}')
    assert a.outcome == "refuse"
    assert a.sql is None
    assert a.reason == "no ad spend data"


def test_last_json_object_wins() -> None:
    text = ('{"outcome": "sql", "sql": "SELECT 1"} on reflection '
            '{"outcome": "sql", "sql": "SELECT 9"}')
    assert parse_answer(text).sql == "SELECT 9"


def test_trailing_semicolon_is_stripped() -> None:
    assert parse_answer('{"outcome": "sql", "sql": "SELECT 1;"}').sql == "SELECT 1"


def test_no_json_is_invalid() -> None:
    assert parse_answer("The revenue was 441,743.75").outcome == "invalid"


def test_sql_outcome_without_sql_is_invalid() -> None:
    assert parse_answer('{"outcome": "sql", "sql": ""}').outcome == "invalid"


def test_unknown_outcome_is_invalid() -> None:
    assert parse_answer('{"outcome": "maybe", "sql": "SELECT 1"}').outcome == "invalid"


def test_empty_text_is_invalid() -> None:
    assert parse_answer("").outcome == "invalid"
