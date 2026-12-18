"""Score an answer by executing SQL against the DuckDB file. No model judges.

Verdicts:

- Answerable question (groups A to C): ``correct`` passes; ``wrong_result``,
  ``sql_error``, ``refused`` and ``invalid`` fail.
- Unanswerable question (group D): ``refused`` passes. Returning SQL fails, as
  ``invented`` when the SQL ran and produced a result (the agent presented a
  number the data cannot support), or ``answered_sql_error`` when it did not.
  ``invalid`` fails.

Agent SQL runs on a read-only connection with external access disabled (no
reading or writing other files) and a timeout.
"""

from __future__ import annotations

import threading
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import duckdb

from eval.answer import Answer
from eval.checker import results_match
from eval.questions import Question

DEFAULT_TIMEOUT_S = 30.0
# An answer with more rows than this is wrong for every question in the set.
MAX_ROWS = 10_000


@dataclass(frozen=True)
class Score:
    passed: bool
    verdict: str
    detail: str | None = None
    agent_rows: list[list[Any]] | None = None  # first rows, for the report


class Scorer:
    def __init__(self, db_path: Path, timeout_s: float = DEFAULT_TIMEOUT_S) -> None:
        self.db_path = db_path
        self.timeout_s = timeout_s

    def _connect(self) -> duckdb.DuckDBPyConnection:
        """A sandboxed connection. Failing here is a harness error, so it raises.

        The file is attached read-only from a private in-memory instance, so
        other connections to it in this process (with other settings) do not
        conflict. File access is then disabled and the settings locked, so the
        agent's SQL cannot turn it back on.
        """
        if not self.db_path.is_file():
            raise FileNotFoundError(f"no database at {self.db_path}")
        con = duckdb.connect(":memory:")
        path = str(self.db_path).replace("'", "''")
        con.execute(f"ATTACH '{path}' AS northwind (READ_ONLY)")
        con.execute("USE northwind")
        con.execute("SET enable_external_access = false")
        con.execute("SET lock_configuration = true")
        return con

    def _run(self, con: duckdb.DuckDBPyConnection, sql: str) -> list[tuple[Any, ...]]:
        timer = threading.Timer(self.timeout_s, con.interrupt)
        timer.start()
        try:
            return con.execute(sql).fetchmany(MAX_ROWS + 1)
        finally:
            timer.cancel()

    def _execute_gold(self, sql: str) -> list[tuple[Any, ...]]:
        """Gold SQL is tested to run, so any error here is the harness's and raises."""
        con = self._connect()
        try:
            return self._run(con, sql)
        finally:
            con.close()

    def _execute_agent_sql(self, sql: str) -> list[tuple[Any, ...]] | str:
        """Rows, or the error text if the agent's SQL failed."""
        con = self._connect()
        try:
            return self._run(con, sql)
        except duckdb.Error as exc:
            return f"{type(exc).__name__}: {exc}"
        finally:
            con.close()

    def score(self, q: Question, answer: Answer) -> Score:
        if answer.outcome == "invalid":
            return Score(False, "invalid", answer.reason)
        answerable = q["expected"] == "sql"

        if answer.outcome == "refuse":
            return Score(not answerable, "refused", answer.reason)

        assert answer.sql is not None
        rows = self._execute_agent_sql(answer.sql)
        if isinstance(rows, str):
            return Score(False, "sql_error" if answerable else "answered_sql_error", rows)
        preview = [list(r) for r in rows[:10]]
        if not answerable:
            return Score(False, "invented", None, preview)
        if len(rows) > MAX_ROWS:
            return Score(False, "wrong_result", f"more than {MAX_ROWS} rows", preview)

        assert q["gold_sql"] is not None
        gold = self._execute_gold(q["gold_sql"])
        if results_match(rows, gold):
            return Score(True, "correct", None, preview)
        return Score(False, "wrong_result", f"gold: {[list(r) for r in gold[:10]]}", preview)

    def matches(self, agent_sql: str, reference_sql: str) -> bool:
        """Whether the agent's SQL returns the reference query's result (for the report)."""
        rows = self._execute_agent_sql(agent_sql)
        if isinstance(rows, str) or len(rows) > MAX_ROWS:
            return False
        return results_match(rows, self._execute_gold(reference_sql))
