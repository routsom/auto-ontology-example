"""The generator must be deterministic: same seed, same data."""

from pathlib import Path

import duckdb

from data.generate import EXPECTED_DIGEST, SEED, build, content_digest


def test_default_seed_gives_the_pinned_data(built_db: Path) -> None:
    assert content_digest(built_db) == EXPECTED_DIGEST


def test_same_seed_gives_identical_data(tmp_path: Path, built_db: Path) -> None:
    again = tmp_path / "again.duckdb"
    build(again, seed=SEED)
    assert content_digest(again) == content_digest(built_db)


def test_different_seed_gives_different_data(tmp_path: Path, built_db: Path) -> None:
    other = tmp_path / "other.duckdb"
    build(other, seed=SEED + 1)
    assert content_digest(other) != content_digest(built_db)


def test_names_used_in_questions_are_unique(con: duckdb.DuckDBPyConnection) -> None:
    """Questions refer to accounts and billing entities by name."""
    for table, column in [("accounts", "name"), ("billing_entities", "legal_name")]:
        (dupes,) = con.execute(
            f"SELECT count(*) - count(DISTINCT {column}) FROM {table}"
        ).fetchone()
        assert dupes == 0, f"{table}.{column} has {dupes} duplicates"


def test_has_the_tables_the_scenario_needs(con: duckdb.DuckDBPyConnection) -> None:
    tables = {r[0] for r in con.execute(
        "SELECT table_name FROM information_schema.tables"
    ).fetchall()}
    assert {"accounts", "billing_entities", "orders", "invoices", "refunds",
            "users", "licence_seats", "logins"} <= tables
