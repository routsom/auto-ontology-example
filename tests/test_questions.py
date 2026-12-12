"""The question set is well formed and every gold query runs on the generated data."""

import json
from collections import Counter
from pathlib import Path

import duckdb
import pytest

from data.generate import build

QUESTIONS_PATH = Path(__file__).parents[1] / "eval" / "questions.json"
QUESTIONS = json.loads(QUESTIONS_PATH.read_text())
ANSWERABLE = [q for q in QUESTIONS if q["group"] != "D"]
DEFINITION_SENSITIVE = [q for q in QUESTIONS if q["group"] == "B"]


@pytest.fixture(scope="module")
def con(tmp_path_factory: pytest.TempPathFactory) -> duckdb.DuckDBPyConnection:
    path = tmp_path_factory.mktemp("db") / "northwind.duckdb"
    build(path)
    return duckdb.connect(str(path), read_only=True)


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
            assert q["gold_sql"].strip(), q["id"]


@pytest.mark.parametrize("q", ANSWERABLE, ids=lambda q: q["id"])
def test_gold_sql_returns_non_empty_result(con: duckdb.DuckDBPyConnection, q: dict) -> None:
    rows = con.execute(q["gold_sql"]).fetchall()
    assert rows, f"{q['id']} returned no rows"
    assert any(v is not None for row in rows for v in row), f"{q['id']} returned only NULLs"


@pytest.mark.parametrize("q", DEFINITION_SENSITIVE, ids=lambda q: q["id"])
def test_certified_and_other_reading_disagree(con: duckdb.DuckDBPyConnection, q: dict) -> None:
    """Group B exists to show the definition matters, so the readings must differ."""
    gold = sorted(con.execute(q["gold_sql"]).fetchall())
    alt = sorted(con.execute(q["alt_sql"]).fetchall())
    assert gold != alt, f"{q['id']}: certified and other reading give the same answer"
