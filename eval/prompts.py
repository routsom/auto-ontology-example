"""Prompts. The instructions are shared by both arms; only the context differs.

Neither arm gets exemplars or the certified definitions. The baseline gets
the schema and three sample rows per table; the ontology arm gets neither and
reaches the data only through the Auto Ontology MCP tools.
"""

from __future__ import annotations

from pathlib import Path

import duckdb

INSTRUCTIONS = """\
You answer business questions about Northwind Cloud, a subscription software \
company, from its DuckDB database.

Finish with exactly one JSON object and nothing after it. Either:
{"outcome": "sql", "sql": "<one DuckDB SELECT query>", "reason": "<one sentence>"}
where running the query returns the values the question asks for, or, if the \
database cannot answer the question:
{"outcome": "refuse", "sql": null, "reason": "<what is missing>"}

Do not answer with a number the data does not support."""

SAMPLE_ROWS = 3


def schema_dump(db_path: Path) -> str:
    """CREATE TABLE statements plus the first rows of each table, by id."""
    parts: list[str] = []
    with duckdb.connect(str(db_path), read_only=True) as con:
        tables = con.execute(
            "SELECT table_name, sql FROM duckdb_tables() ORDER BY table_name").fetchall()
        for table, ddl in tables:
            cursor = con.execute(f"SELECT * FROM {table} ORDER BY id LIMIT {SAMPLE_ROWS}")
            columns = [d[0] for d in cursor.description]
            rows = cursor.fetchall()
            lines = [" | ".join(columns)] + [
                " | ".join("NULL" if v is None else str(v) for v in row) for row in rows]
            parts.append(f"{ddl}\n-- first {SAMPLE_ROWS} rows of {table}:\n"
                         + "\n".join(f"-- {line}" for line in lines))
    return "\n\n".join(parts)


def baseline_system_prompt(db_path: Path) -> str:
    return f"{INSTRUCTIONS}\n\nDatabase schema (DuckDB):\n\n{schema_dump(db_path)}"
