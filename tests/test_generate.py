"""The generator must be deterministic: same seed, same data."""

import hashlib
from pathlib import Path

import duckdb

from data.generate import SEED, build


def content_digest(db_path: Path) -> str:
    """Hash every table's rows in a fixed order.

    Compares contents, not file bytes: DuckDB's file layout is not guaranteed
    to be byte-identical between two writes of the same data.
    """
    digest = hashlib.sha256()
    with duckdb.connect(str(db_path), read_only=True) as con:
        tables = [r[0] for r in con.execute(
            "SELECT table_name FROM information_schema.tables ORDER BY table_name"
        ).fetchall()]
        assert tables, "database has no tables"
        for table in tables:
            digest.update(table.encode())
            for row in con.execute(f"SELECT * FROM {table} ORDER BY ALL").fetchall():
                digest.update(repr(row).encode())
    return digest.hexdigest()


def test_same_seed_gives_identical_data(tmp_path: Path) -> None:
    first, second = tmp_path / "a.duckdb", tmp_path / "b.duckdb"
    build(first, seed=SEED)
    build(second, seed=SEED)
    assert content_digest(first) == content_digest(second)


def test_different_seed_gives_different_data(tmp_path: Path) -> None:
    first, second = tmp_path / "a.duckdb", tmp_path / "b.duckdb"
    build(first, seed=SEED)
    build(second, seed=SEED + 1)
    assert content_digest(first) != content_digest(second)


def test_names_used_in_questions_are_unique(tmp_path: Path) -> None:
    """Questions refer to accounts and billing entities by name."""
    path = tmp_path / "n.duckdb"
    build(path)
    with duckdb.connect(str(path), read_only=True) as con:
        for table, column in [("accounts", "name"), ("billing_entities", "legal_name")]:
            (dupes,) = con.execute(
                f"SELECT count(*) - count(DISTINCT {column}) FROM {table}"
            ).fetchone()
            assert dupes == 0, f"{table}.{column} has {dupes} duplicates"


def test_has_the_tables_the_scenario_needs(tmp_path: Path) -> None:
    path = tmp_path / "n.duckdb"
    build(path)
    with duckdb.connect(str(path), read_only=True) as con:
        tables = {r[0] for r in con.execute(
            "SELECT table_name FROM information_schema.tables"
        ).fetchall()}
    assert {"accounts", "billing_entities", "orders", "invoices", "refunds",
            "users", "licence_seats", "logins"} <= tables
