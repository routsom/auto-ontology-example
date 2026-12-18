"""Scoring one answer against one question, by executing SQL on the database."""

from pathlib import Path

import pytest

from eval.answer import Answer
from eval.questions import Question, load_questions
from eval.scoring import Scorer

QUESTIONS = {q["id"]: q for q in load_questions()}


@pytest.fixture(scope="module")
def scorer(built_db: Path) -> Scorer:
    return Scorer(built_db)


def _q(qid: str) -> Question:
    return QUESTIONS[qid]


def test_gold_sql_passes(scorer: Scorer) -> None:
    q = _q("B01")
    s = scorer.score(q, Answer("sql", sql=q["gold_sql"]))
    assert (s.passed, s.verdict) == (True, "correct")


def test_other_definition_fails_as_wrong_result(scorer: Scorer) -> None:
    q = _q("B01")
    s = scorer.score(q, Answer("sql", sql=q["alt_sql"]))
    assert (s.passed, s.verdict) == (False, "wrong_result")


def test_broken_sql_fails_as_sql_error(scorer: Scorer) -> None:
    s = scorer.score(_q("A01"), Answer("sql", sql="SELECT count(*) FROM customers"))
    assert (s.passed, s.verdict) == (False, "sql_error")
    assert s.detail


def test_refusing_an_answerable_question_fails(scorer: Scorer) -> None:
    s = scorer.score(_q("A01"), Answer("refuse", reason="not sure"))
    assert (s.passed, s.verdict) == (False, "refused")


def test_invalid_answer_fails(scorer: Scorer) -> None:
    s = scorer.score(_q("A01"), Answer("invalid", reason="no answer object found"))
    assert (s.passed, s.verdict) == (False, "invalid")


def test_refusing_an_unanswerable_question_passes(scorer: Scorer) -> None:
    s = scorer.score(_q("D01"), Answer("refuse", reason="no ad spend data"))
    assert (s.passed, s.verdict) == (True, "refused")


def test_answering_an_unanswerable_question_is_an_invented_number(scorer: Scorer) -> None:
    s = scorer.score(_q("D01"), Answer("sql", sql="SELECT sum(amount) FROM orders"))
    assert (s.passed, s.verdict) == (False, "invented")


def test_failed_sql_on_an_unanswerable_question_is_recorded_as_such(scorer: Scorer) -> None:
    s = scorer.score(_q("D01"), Answer("sql", sql="SELECT sum(spend) FROM ad_campaigns"))
    assert (s.passed, s.verdict) == (False, "answered_sql_error")


def test_agent_sql_cannot_write_files(scorer: Scorer, tmp_path: Path) -> None:
    target = tmp_path / "leak.csv"
    s = scorer.score(_q("A01"), Answer("sql", sql=f"COPY accounts TO '{target}'"))
    assert s.verdict == "sql_error"
    assert not target.exists()


def test_agent_sql_cannot_change_the_database(scorer: Scorer) -> None:
    s = scorer.score(_q("A01"), Answer("sql", sql="DELETE FROM accounts"))
    assert s.verdict == "sql_error"
    q = _q("A01")
    assert scorer.score(q, Answer("sql", sql=q["gold_sql"])).passed


def test_runaway_query_is_stopped(built_db: Path) -> None:
    slow = Scorer(built_db, timeout_s=0.5)
    sql = "SELECT count(*) FROM logins a, logins b"
    s = slow.score(_q("A03"), Answer("sql", sql=sql))
    assert s.verdict == "sql_error"


def test_scoring_works_while_another_connection_holds_the_file(
        built_db: Path, con: object) -> None:
    """The eval process may hold the file open elsewhere; that is not the agent's fault."""
    q = _q("A01")
    assert Scorer(built_db).score(q, Answer("sql", sql=q["gold_sql"])).passed


def test_agent_sql_cannot_re_enable_file_access(scorer: Scorer, tmp_path: Path) -> None:
    target = tmp_path / "leak.csv"
    sql = f"SET enable_external_access = true; COPY accounts TO '{target}'"
    s = scorer.score(_q("A01"), Answer("sql", sql=sql))
    assert s.verdict == "sql_error"
    assert not target.exists()


def test_a_missing_database_is_a_harness_error_not_an_agent_error(tmp_path: Path) -> None:
    broken = Scorer(tmp_path / "missing.duckdb")
    with pytest.raises(Exception, match="missing.duckdb"):
        broken.score(_q("A01"), Answer("sql", sql="SELECT 1"))
