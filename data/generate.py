"""Build data/northwind.duckdb: a fictional subscription software company.

Deterministic: the same seed always produces the same rows. All data is
synthetic. Names, emails and amounts are generated, not sampled from anything
real.

Run: uv run python -m data.generate
"""

from __future__ import annotations

import csv
import hashlib
import itertools
import random
import tempfile
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Any

import duckdb

SEED = 20261212
DEFAULT_PATH = Path(__file__).parent / "northwind.duckdb"

# Orders and invoices run from January 2025 to this date. Questions in
# eval/questions.json name explicit periods that end on or before it.
ORDERS_START = date(2025, 1, 1)
DATA_END = date(2026, 11, 30)

N_ACCOUNTS = 120

# Content digest of the database built with SEED (see content_digest). Tests
# check it, and eval runs refuse to start on a database that does not match.
# If you change the generator on purpose, update this value, rerun both eval
# arms and record the change in NOTES.md.
EXPECTED_DIGEST = "67b04cb62e9b4889005442b817b4ee3008c0ff3ee10192c53f88cabc428dea2b"

SCHEMA = {
    "accounts": """
        id INTEGER PRIMARY KEY,
        name VARCHAR NOT NULL,
        segment VARCHAR NOT NULL,
        region VARCHAR NOT NULL,
        created_at DATE NOT NULL
    """,
    "billing_entities": """
        id INTEGER PRIMARY KEY,
        account_id INTEGER NOT NULL REFERENCES accounts(id),
        legal_name VARCHAR NOT NULL,
        country VARCHAR NOT NULL,
        status VARCHAR NOT NULL,
        created_at DATE NOT NULL
    """,
    "users": """
        id INTEGER PRIMARY KEY,
        account_id INTEGER NOT NULL REFERENCES accounts(id),
        email VARCHAR NOT NULL,
        created_at DATE NOT NULL
    """,
    "licence_seats": """
        id INTEGER PRIMARY KEY,
        customer_id INTEGER NOT NULL REFERENCES accounts(id),
        user_id INTEGER REFERENCES users(id),
        status VARCHAR NOT NULL,
        assigned_at DATE,
        revoked_at DATE
    """,
    "logins": """
        id INTEGER PRIMARY KEY,
        user_id INTEGER NOT NULL REFERENCES users(id),
        logged_in_at TIMESTAMP NOT NULL,
        client VARCHAR NOT NULL
    """,
    "orders": """
        id INTEGER PRIMARY KEY,
        customer_id INTEGER NOT NULL REFERENCES accounts(id),
        billing_entity_id INTEGER NOT NULL REFERENCES billing_entities(id),
        created_at DATE NOT NULL,
        signed_at DATE,
        term_months INTEGER NOT NULL,
        amount DECIMAL(12, 2) NOT NULL,
        status VARCHAR NOT NULL
    """,
    "invoices": """
        id INTEGER PRIMARY KEY,
        customer_id INTEGER NOT NULL REFERENCES billing_entities(id),
        order_id INTEGER NOT NULL REFERENCES orders(id),
        period_start DATE NOT NULL,
        issued_at DATE NOT NULL,
        due_at DATE NOT NULL,
        amount DECIMAL(12, 2) NOT NULL,
        status VARCHAR NOT NULL
    """,
    "refunds": """
        id INTEGER PRIMARY KEY,
        invoice_id INTEGER NOT NULL REFERENCES invoices(id),
        created_at DATE NOT NULL,
        amount DECIMAL(12, 2) NOT NULL,
        kind VARCHAR NOT NULL,
        status VARCHAR NOT NULL
    """,
}

# Account names are prefix + stem + industry, e.g. "Bluewater Partners".
_NAME_PREFIXES = ["Bright", "Cedar", "North", "Silver", "Blue", "Granite", "Harbor", "Iron",
                  "Juniper", "Kestrel", "Lumen", "Maple", "Nimbus", "Orchid", "Pine", "Quarry",
                  "River", "Summit", "Tidal", "Willow"]
_NAME_STEMS = ["water", "field", "gate", "stone", "ridge", "brook", "light", "works",
               "point", "line"]
_NAME_INDUSTRIES = ["Labs", "Systems", "Health", "Logistics", "Foods", "Retail", "Energy",
                    "Analytics", "Partners", "Studios"]

# segment: (share of accounts, contract size multiplier)
_SEGMENTS = {"enterprise": (0.2, 9.0), "mid-market": (0.35, 3.0), "smb": (0.45, 1.0)}
# region: (share of accounts, countries its billing entities are registered in)
_REGIONS = {"NA": (0.5, ["US", "CA"]), "EMEA": (0.35, ["GB", "DE", "FR", "NL"]),
            "APAC": (0.15, ["AU", "JP", "SG"])}
_ENTITY_SUFFIX = {"US": "Inc.", "CA": "Ltd.", "GB": "Ltd", "DE": "GmbH", "FR": "SAS",
                  "NL": "B.V.", "AU": "Pty Ltd", "JP": "K.K.", "SG": "Pte. Ltd."}
_ENTITY_QUALIFIERS = ["", " Holdings", " International", " Services", " Group"]
# login habit: (share of users, (min, max) days between logins)
_LOGIN_HABITS = {"daily": (0.25, (1, 3)), "weekly": (0.25, (5, 12)),
                 "rare": (0.2, (20, 60)), "lapsed": (0.3, (3, 10))}
_CLIENTS = {"web": 0.6, "desktop": 0.25, "mobile": 0.15}

Row = dict[str, Any]


def _weighted(rng: random.Random, options: dict[str, float]) -> str:
    return rng.choices(list(options), weights=list(options.values()))[0]


def _rand_date(rng: random.Random, start: date, end: date) -> date:
    return start + timedelta(days=rng.randint(0, max(0, (end - start).days)))


def _first_of_next_month(d: date) -> date:
    return date(d.year + (d.month == 12), d.month % 12 + 1, 1)


def _add_months(d: date, months: int) -> date:
    m = d.month - 1 + months
    return date(d.year + m // 12, m % 12 + 1, 1)


class _Generator:
    """Holds the random source, the id sequences and the rows built so far."""

    def __init__(self, rng: random.Random) -> None:
        self.rng = rng
        self.rows: dict[str, list[Row]] = {table: [] for table in SCHEMA}
        self._ids = {table: itertools.count(1) for table in SCHEMA}
        self._account_names: set[str] = set()
        self._legal_names: set[str] = set()

    def _add(self, table: str, **row: Any) -> int:
        row_id = next(self._ids[table])
        self.rows[table].append({"id": row_id, **row})
        return row_id

    def run(self) -> dict[str, list[Row]]:
        for _ in range(N_ACCOUNTS):
            self._account()
        return self.rows

    def _account(self) -> None:
        rng = self.rng
        while True:
            name = (f"{rng.choice(_NAME_PREFIXES)}{rng.choice(_NAME_STEMS)} "
                    f"{rng.choice(_NAME_INDUSTRIES)}")
            if name not in self._account_names:
                self._account_names.add(name)
                break
        segment = _weighted(rng, {s: share for s, (share, _) in _SEGMENTS.items()})
        region = _weighted(rng, {r: share for r, (share, _) in _REGIONS.items()})
        created = _rand_date(rng, date(2024, 6, 1), date(2026, 6, 30))
        account_id = self._add("accounts", name=name, segment=segment, region=region,
                               created_at=created)

        entity_ids = self._billing_entities(account_id, name, region, created)
        n_users = {"enterprise": rng.randint(25, 45), "mid-market": rng.randint(10, 25),
                   "smb": rng.randint(3, 10)}[segment]
        slug = name.split()[0].lower()
        for _ in range(n_users):
            self._user(account_id, slug, created)
        # Spare seats bought but never assigned.
        for _ in range(rng.randint(0, max(1, n_users // 3))):
            self._add("licence_seats", customer_id=account_id, user_id=None,
                      status="unassigned", assigned_at=None, revoked_at=None)
        for _ in range(rng.randint(1, 5)):
            self._order(account_id, entity_ids, _SEGMENTS[segment][1], created)

    def _billing_entities(self, account_id: int, name: str, region: str,
                          created: date) -> list[int]:
        """An account can be billed through several legal entities."""
        rng = self.rng
        n_entities = rng.choices([1, 2, 3, 4], weights=[0.45, 0.3, 0.17, 0.08])[0]
        entity_ids = []
        for _ in range(n_entities):
            country = rng.choice(_REGIONS[region][1])
            status = "closed" if rng.random() < 0.08 else "active"
            legal_name = next(
                candidate
                for qualifier in _ENTITY_QUALIFIERS
                if (candidate := f"{name}{qualifier} {_ENTITY_SUFFIX[country]}")
                not in self._legal_names
            )
            self._legal_names.add(legal_name)
            entity_ids.append(self._add(
                "billing_entities", account_id=account_id, legal_name=legal_name,
                country=country, status=status,
                created_at=created + timedelta(days=rng.randint(0, 20)),
            ))
        return entity_ids

    def _user(self, account_id: int, slug: str, account_created: date) -> None:
        """A user, their seat (accounts buy more seats than they use) and their logins."""
        rng = self.rng
        created = _rand_date(rng, account_created,
                             min(DATA_END, account_created + timedelta(days=300)))
        user_id = next(self._ids["users"])
        self.rows["users"].append({"id": user_id, "account_id": account_id,
                                   "email": f"user{user_id}@{slug}.example",
                                   "created_at": created})

        seat_draw = rng.random()
        if seat_draw < 0.82:
            self._add("licence_seats", customer_id=account_id, user_id=user_id,
                      status="assigned", assigned_at=created, revoked_at=None)
        elif seat_draw < 0.95:
            self._add("licence_seats", customer_id=account_id, user_id=user_id,
                      status="revoked", assigned_at=created,
                      revoked_at=_rand_date(rng, created, DATA_END))
        # else: the user has no seat (e.g. a viewer).

        # A few heavy users, many occasional ones, many who drifted off.
        habit = _weighted(rng, {h: share for h, (share, _) in _LOGIN_HABITS.items()})
        min_gap, max_gap = _LOGIN_HABITS[habit][1]
        last_day = DATA_END
        if habit == "lapsed":
            last_day = _rand_date(rng, created, DATA_END - timedelta(days=45))
        login_at = datetime.combine(created, datetime.min.time()) + timedelta(
            hours=rng.randint(7, 19), minutes=rng.randint(0, 59))
        until = datetime.combine(last_day, datetime.max.time())
        while login_at <= until:
            self._add("logins", user_id=user_id, logged_in_at=login_at,
                      client=_weighted(rng, _CLIENTS))
            login_at += timedelta(days=rng.randint(min_gap, max_gap),
                                  hours=rng.randint(-3, 3), minutes=rng.randint(0, 59))

    def _order(self, account_id: int, entity_ids: list[int], size: float,
               account_created: date) -> None:
        """A contract booked at signing, then billed monthly over its term."""
        rng = self.rng
        created = _rand_date(rng, max(account_created, ORDERS_START), DATA_END)
        term = rng.choice([12, 12, 24])
        amount = round(round(size * rng.uniform(400, 1600), 0) * term, 2)
        status_draw = rng.random()
        if created > DATA_END - timedelta(days=20) or status_draw < 0.04:
            status, signed = "pending", None
        elif status_draw < 0.11:
            # Cancelled means the deal fell through before signing.
            status, signed = "cancelled", None
        else:
            status, signed = "signed", created + timedelta(days=rng.randint(1, 30))
        if signed and signed > DATA_END:
            status, signed = "pending", None
        billed_by = rng.choice(entity_ids)
        order_id = self._add("orders", customer_id=account_id, billing_entity_id=billed_by,
                             created_at=created, signed_at=signed, term_months=term,
                             amount=amount, status=status)
        if status == "signed":
            assert signed is not None
            self._invoices(order_id, billed_by, signed, term, amount)

    def _invoices(self, order_id: int, billed_by: int, signed: date, term: int,
                  amount: float) -> None:
        rng = self.rng
        period = _first_of_next_month(signed)
        for _ in range(term):
            if period > DATA_END:
                break
            issued = period + timedelta(days=rng.randint(0, 3))
            due = issued + timedelta(days=30)
            if rng.random() < 0.03:
                status = "void"
            elif due < DATA_END - timedelta(days=rng.randint(0, 40)):
                status = "paid"
            else:
                status = "open"
            invoice_amount = round(amount / term, 2)
            invoice_id = self._add("invoices", customer_id=billed_by, order_id=order_id,
                                   period_start=period, issued_at=issued, due_at=due,
                                   amount=invoice_amount, status=status)
            # Refunds and credit notes against paid invoices.
            if status == "paid" and rng.random() < 0.05:
                kind = rng.choice(["refund", "credit"])
                share = rng.choice([1.0, 0.5, 0.25])
                created = min(DATA_END, issued + timedelta(days=rng.randint(5, 75)))
                refund_status = "rejected" if rng.random() < 0.12 else "processed"
                self._add("refunds", invoice_id=invoice_id, created_at=created,
                          amount=round(invoice_amount * share, 2), kind=kind,
                          status=refund_status)
            period = _add_months(period, 1)


def _write_csv(path: Path, rows: list[Row]) -> None:
    with path.open("w", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=list(rows[0]))
        writer.writeheader()
        writer.writerows({k: "" if v is None else v for k, v in row.items()} for row in rows)


def build(path: Path = DEFAULT_PATH, seed: int = SEED) -> None:
    """Write a fresh database at ``path`` from ``seed``. Overwrites the file."""
    rows = _Generator(random.Random(seed)).run()
    path.unlink(missing_ok=True)
    path.with_suffix(path.suffix + ".wal").unlink(missing_ok=True)
    with tempfile.TemporaryDirectory() as tmp, duckdb.connect(str(path)) as con:
        for table, columns in SCHEMA.items():
            con.execute(f"CREATE TABLE {table} ({columns})")
            csv_path = Path(tmp) / f"{table}.csv"
            _write_csv(csv_path, rows[table])
            # BY NAME: a row field that does not match a column is an error,
            # not a silently shifted value.
            con.execute(
                f"INSERT INTO {table} BY NAME SELECT * FROM "
                f"read_csv('{csv_path}', header = true, all_varchar = true, nullstr = '')"
            )
        con.execute("CHECKPOINT")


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
        for table in tables:
            digest.update(table.encode())
            for row in con.execute(f"SELECT * FROM {table} ORDER BY ALL").fetchall():
                digest.update(repr(row).encode())
    return digest.hexdigest()


def main() -> None:
    build()
    with duckdb.connect(str(DEFAULT_PATH), read_only=True) as con:
        for table in SCHEMA:
            (count,) = con.execute(f"SELECT count(*) FROM {table}").fetchone() or (0,)
            print(f"{table:17} {count:>8}")
    print(f"wrote {DEFAULT_PATH}")


if __name__ == "__main__":
    main()
