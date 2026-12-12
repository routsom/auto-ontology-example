"""Build data/northwind.duckdb: a fictional subscription software company.

Deterministic: the same seed always produces the same rows. All data is
synthetic. Names, emails and amounts are generated, not sampled from anything
real.

Run: uv run python -m data.generate
"""

from __future__ import annotations

import csv
import random
import tempfile
from collections.abc import Iterable, Sequence
from datetime import date, datetime, timedelta
from pathlib import Path

import duckdb

SEED = 20261212
DEFAULT_PATH = Path(__file__).parent / "northwind.duckdb"

# Orders and invoices run from January 2025 to this date. Questions in
# eval/questions.json name explicit periods that end on or before it.
ORDERS_START = date(2025, 1, 1)
DATA_END = date(2026, 11, 30)

N_ACCOUNTS = 120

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

_NAME_A = ["Bright", "Cedar", "North", "Silver", "Blue", "Granite", "Harbor", "Iron",
           "Juniper", "Kestrel", "Lumen", "Maple", "Nimbus", "Orchid", "Pine", "Quarry",
           "River", "Summit", "Tidal", "Willow"]
_NAME_B = ["water", "field", "gate", "stone", "ridge", "brook", "light", "works",
           "point", "line"]
_NAME_C = ["Labs", "Systems", "Health", "Logistics", "Foods", "Retail", "Energy",
           "Analytics", "Partners", "Studios"]
_COUNTRIES = {"NA": ["US", "CA"], "EMEA": ["GB", "DE", "FR", "NL"], "APAC": ["AU", "JP", "SG"]}
_ENTITY_SUFFIX = {"US": "Inc.", "CA": "Ltd.", "GB": "Ltd", "DE": "GmbH", "FR": "SAS",
                  "NL": "B.V.", "AU": "Pty Ltd", "JP": "K.K.", "SG": "Pte. Ltd."}
_ENTITY_QUALIFIERS = ["", " Holdings", " International", " Services", " Group"]
# Monthly list price per seat by segment, before contract size scaling.
_SEGMENT_SCALE = {"enterprise": 9.0, "mid-market": 3.0, "smb": 1.0}


def _days(start: date, end: date) -> int:
    return (end - start).days


def _rand_date(rng: random.Random, start: date, end: date) -> date:
    return start + timedelta(days=rng.randint(0, max(0, _days(start, end))))


def _first_of_next_month(d: date) -> date:
    return date(d.year + (d.month == 12), d.month % 12 + 1, 1)


def _add_months(d: date, months: int) -> date:
    m = d.month - 1 + months
    return date(d.year + m // 12, m % 12 + 1, 1)


def _generate(rng: random.Random) -> dict[str, list[Sequence[object]]]:
    rows: dict[str, list[Sequence[object]]] = {name: [] for name in SCHEMA}
    used_names: set[str] = set()
    used_legal_names: set[str] = set()

    entity_id = user_id = seat_id = login_id = order_id = invoice_id = refund_id = 0

    for account_id in range(1, N_ACCOUNTS + 1):
        while True:
            name = f"{rng.choice(_NAME_A)}{rng.choice(_NAME_B)} {rng.choice(_NAME_C)}"
            if name not in used_names:
                used_names.add(name)
                break
        segment = rng.choices(list(_SEGMENT_SCALE), weights=[0.2, 0.35, 0.45])[0]
        region = rng.choices(list(_COUNTRIES), weights=[0.5, 0.35, 0.15])[0]
        created = _rand_date(rng, date(2024, 6, 1), date(2026, 6, 30))
        rows["accounts"].append((account_id, name, segment, region, created))

        # Billing entities: an account can be billed through several legal entities.
        n_entities = rng.choices([1, 2, 3, 4], weights=[0.45, 0.3, 0.17, 0.08])[0]
        entity_ids: list[int] = []
        for _ in range(n_entities):
            entity_id += 1
            country = rng.choice(_COUNTRIES[region])
            status = "closed" if rng.random() < 0.08 else "active"
            legal = next(
                candidate
                for qualifier in _ENTITY_QUALIFIERS
                if (candidate := f"{name}{qualifier} {_ENTITY_SUFFIX[country]}")
                not in used_legal_names
            )
            used_legal_names.add(legal)
            rows["billing_entities"].append(
                (entity_id, account_id, legal, country, status,
                 created + timedelta(days=rng.randint(0, 20)))
            )
            entity_ids.append(entity_id)

        # Users and seats. Accounts buy more seats than they use.
        n_users = {"enterprise": rng.randint(25, 45), "mid-market": rng.randint(10, 25),
                   "smb": rng.randint(3, 10)}[segment]
        account_users: list[tuple[int, date]] = []
        slug = name.split()[0].lower()
        for _ in range(n_users):
            user_id += 1
            u_created = _rand_date(rng, created, min(DATA_END, created + timedelta(days=300)))
            rows["users"].append((user_id, account_id, f"user{user_id}@{slug}.example",
                                  u_created))
            account_users.append((user_id, u_created))

            seat_id += 1
            roll = rng.random()
            if roll < 0.82:
                rows["licence_seats"].append(
                    (seat_id, account_id, user_id, "assigned", u_created, None))
            elif roll < 0.95:
                revoked = _rand_date(rng, u_created, DATA_END)
                rows["licence_seats"].append(
                    (seat_id, account_id, user_id, "revoked", u_created, revoked))
            # else: user has no seat (e.g. a viewer)

            # Logins: a few heavy users, many occasional, many who drifted off.
            habit = rng.choices(["daily", "weekly", "rare", "lapsed"],
                                weights=[0.25, 0.25, 0.2, 0.3])[0]
            gap = {"daily": (1, 3), "weekly": (5, 12), "rare": (20, 60), "lapsed": (3, 10)}[habit]
            stop = DATA_END
            if habit == "lapsed":
                stop = _rand_date(rng, u_created, DATA_END - timedelta(days=45))
            t = datetime.combine(u_created, datetime.min.time()) + timedelta(
                hours=rng.randint(7, 19), minutes=rng.randint(0, 59))
            end_dt = datetime.combine(stop, datetime.max.time())
            while t <= end_dt:
                login_id += 1
                rows["logins"].append((login_id, user_id, t,
                                       rng.choices(["web", "desktop", "mobile"],
                                                   weights=[0.6, 0.25, 0.15])[0]))
                t += timedelta(days=rng.randint(*gap), hours=rng.randint(-3, 3),
                               minutes=rng.randint(0, 59))

        # Spare seats bought but never assigned.
        for _ in range(rng.randint(0, max(1, n_users // 3))):
            seat_id += 1
            rows["licence_seats"].append((seat_id, account_id, None, "unassigned", None, None))

        # Orders: contracts booked at signing, billed monthly over the term.
        scale = _SEGMENT_SCALE[segment]
        n_orders = rng.randint(1, 5)
        for _ in range(n_orders):
            order_id += 1
            o_created = _rand_date(rng, max(created, ORDERS_START), DATA_END)
            term = rng.choice([12, 12, 24])
            monthly = round(scale * rng.uniform(400, 1600), 0)
            amount = round(monthly * term, 2)
            roll = rng.random()
            if o_created > DATA_END - timedelta(days=20) or roll < 0.04:
                status, signed = "pending", None
            elif roll < 0.11:
                status, signed = "cancelled", o_created + timedelta(days=rng.randint(1, 30))
            else:
                status, signed = "signed", o_created + timedelta(days=rng.randint(1, 30))
            if signed and signed > DATA_END:
                status, signed = "pending", None
            billed_by = rng.choice(entity_ids)
            rows["orders"].append((order_id, account_id, billed_by, o_created, signed,
                                   term, amount, status))

            if status != "signed":
                continue
            assert signed is not None
            period = _first_of_next_month(signed)
            for _ in range(term):
                if period > DATA_END:
                    break
                invoice_id += 1
                issued = period + timedelta(days=rng.randint(0, 3))
                due = issued + timedelta(days=30)
                if rng.random() < 0.03:
                    inv_status = "void"
                elif due < DATA_END - timedelta(days=rng.randint(0, 40)):
                    inv_status = "paid"
                else:
                    inv_status = "open"
                inv_amount = round(amount / term, 2)
                rows["invoices"].append((invoice_id, billed_by, order_id, period, issued,
                                         due, inv_amount, inv_status))

                # Refunds and credit notes against paid invoices.
                if inv_status == "paid" and rng.random() < 0.05:
                    refund_id += 1
                    kind = rng.choice(["refund", "credit"])
                    share = rng.choice([1.0, 0.5, 0.25])
                    r_created = min(DATA_END, issued + timedelta(days=rng.randint(5, 75)))
                    r_status = "rejected" if rng.random() < 0.12 else "processed"
                    rows["refunds"].append((refund_id, invoice_id, r_created,
                                            round(inv_amount * share, 2), kind, r_status))
                period = _add_months(period, 1)

    return rows


def _write_csv(path: Path, rows: Iterable[Sequence[object]]) -> None:
    with path.open("w", newline="") as f:
        writer = csv.writer(f)
        for row in rows:
            writer.writerow("" if v is None else v for v in row)


def build(path: Path = DEFAULT_PATH, seed: int = SEED) -> None:
    """Write a fresh database at ``path`` from ``seed``. Overwrites the file."""
    rows = _generate(random.Random(seed))
    path.unlink(missing_ok=True)
    path.with_suffix(path.suffix + ".wal").unlink(missing_ok=True)
    with tempfile.TemporaryDirectory() as tmp, duckdb.connect(str(path)) as con:
        for table, columns in SCHEMA.items():
            con.execute(f"CREATE TABLE {table} ({columns})")
            csv_path = Path(tmp) / f"{table}.csv"
            _write_csv(csv_path, rows[table])
            con.execute(
                f"COPY {table} FROM '{csv_path}' (FORMAT csv, HEADER false, NULLSTR '')"
            )
        con.execute("CHECKPOINT")


def main() -> None:
    build()
    with duckdb.connect(str(DEFAULT_PATH), read_only=True) as con:
        for table in SCHEMA:
            (count,) = con.execute(f"SELECT count(*) FROM {table}").fetchone() or (0,)
            print(f"{table:17} {count:>8}")
    print(f"wrote {DEFAULT_PATH}")


if __name__ == "__main__":
    main()
