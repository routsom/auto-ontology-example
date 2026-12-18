"""The generator must be deterministic: same seed, same data."""

import hashlib
from pathlib import Path

import duckdb

from data.generate import SEED, build

# Content digest of the database built with SEED. It catches drift across
# processes, machines and library versions, which comparing two builds in one
# process cannot. If you change the generator on purpose, update this value,
# rerun both eval arms and record the change in NOTES.md.
EXPECTED_DIGEST = "67b04cb62e9b4889005442b817b4ee3008c0ff3ee10192c53f88cabc428dea2b"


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
