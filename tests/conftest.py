from collections.abc import Iterator
from pathlib import Path

import duckdb
import pytest

from data.generate import build


@pytest.fixture(scope="session")
def built_db(tmp_path_factory: pytest.TempPathFactory) -> Path:
    """A database built with the default seed, shared by the whole run."""
    path = tmp_path_factory.mktemp("db") / "northwind.duckdb"
    build(path)
    return path


@pytest.fixture(scope="session")
def con(built_db: Path) -> Iterator[duckdb.DuckDBPyConnection]:
    connection = duckdb.connect(str(built_db), read_only=True)
    yield connection
    connection.close()
