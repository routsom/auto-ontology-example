"""The question set is well formed and every gold query runs on the generated data."""

from collections import Counter

import duckdb
import pytest

from eval.questions import Question, load_questions

QUESTIONS = load_questions()
ANSWERABLE = [q for q in QUESTIONS if q["group"] != "D"]
DEFINITION_SENSITIVE = [q for q in QUESTIONS if q["group"] == "B"]


def test_forty_questions_ten_per_group() -> None:
    assert len(QUESTIONS) == 40
    assert Counter(q["group"] for q in QUESTIONS) == {"A": 10, "B": 10, "C": 10, "D": 10}


def test_ids_are_unique() -> None:
    ids = [q["id"] for q in QUESTIONS]
    assert len(ids) == len(set(ids))


def test_every_question_has_the_required_fields() -> None:
    for q in QUESTIONS:
        assert q["question"].strip(), q["id"]
        if q["group"] == "D":
            assert q["expected"] == "refuse", q["id"]
            assert q["gold_sql"] is None, q["id"]
        else:
            assert q["expected"] == "sql", q["id"]
            assert q["gold_sql"], q["id"]


@pytest.mark.parametrize("q", ANSWERABLE, ids=lambda q: q["id"])
def test_gold_sql_returns_a_real_answer(con: duckdb.DuckDBPyConnection, q: Question) -> None:
    """Non-empty means rows, and no NULL or zero where a value is expected.

    A count of 0 or a sum of NULL would make the question pass for an agent
    that matched nothing, so every value in every row must be present and
    non-zero.
    """
    assert q["gold_sql"]
    rows = con.execute(q["gold_sql"]).fetchall()
    assert rows, f"{q['id']} returned no rows"
    for row in rows:
        for value in row:
            assert value is not None, f"{q['id']} returned NULL in {row}"
            assert value != 0, f"{q['id']} returned 0 in {row}"


@pytest.mark.parametrize("q", DEFINITION_SENSITIVE, ids=lambda q: q["id"])
def test_certified_and_other_reading_disagree(con: duckdb.DuckDBPyConnection,
                                              q: Question) -> None:
    """Group B exists to show the definition matters, so the readings must differ."""
    assert q["gold_sql"] and "alt_sql" in q
    gold = sorted(con.execute(q["gold_sql"]).fetchall())
    alt = sorted(con.execute(q["alt_sql"]).fetchall())
    assert gold != alt, f"{q['id']}: certified and other reading give the same answer"
