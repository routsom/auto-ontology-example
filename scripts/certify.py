"""Certify the compiled Auto Ontology draft against data/DEFINITIONS.md.

    uv run python scripts/certify.py            # show what would change
    uv run python scripts/certify.py --apply    # apply it

Every edit below comes from data/DEFINITIONS.md or from a factual error in the
draft (checked against the data). None comes from the question set: the
expressions are generic (per month, or "ever"), not the gold queries. The
review itself, including what was accepted unchanged, is recorded in
results/certification_log.md.

Uses only NVIDIA's public write API (docs: skills/nvidia-ontology-management):
PATCH a term's name and description and certify them, PATCH a column
attribute's description and certify it, and create SQL attributes. Terms are
found by the table they cover, not by the drafted name, because each
compilation names terms afresh. Relationships cannot be added through this
API; see the log.
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path
from typing import Any

import duckdb

sys.path.insert(0, str(Path(__file__).parent))
from ao_api import get, session  # noqa: E402

ROOT = Path(__file__).parents[1]
DB = ROOT / "data" / "northwind.duckdb"

NON_VOID = "Non-void means status IN ('paid', 'open')."

# table -> certified term name and description (DEFINITIONS.md)
TERMS: dict[str, tuple[str, str]] = {
    "accounts": ("Account", (
        "A row in accounts: the commercial relationship Sales Operations manages. One "
        "account can own several billing entities. This is what Sales calls a "
        "'customer', but it is not a customer: the certified Customer is a billing "
        "entity. Owner: Sales Operations.")),
    "billing_entities": ("Billing Entity", (
        "A billing entity, one per invoice account. Certified meaning of 'Customer' "
        "(owner: Finance, Revenue Accounting): a customer is a billing entity, not an "
        "account; one account can own several billing entities and each is a separate "
        "customer. Customers in a period: distinct billing entities with at least one "
        "non-void invoice whose period_start falls in the period; with no period, at "
        "least one non-void invoice ever. New customers in a period: billing entities "
        "whose earliest non-void invoice has period_start in that period. "
        "billing_entities.status is administrative and does not decide whether "
        "something is a customer. A billing entity never invoiced is not a customer.")),
    "orders": ("Order", (
        "A row in orders: a contract Sales booked. Bookings (owner: Sales Operations) is "
        "orders.amount for orders with status = 'signed', attributed to the month of "
        "signed_at; cancelled and pending orders were never signed. Bookings is what "
        "Sales calls 'revenue', but it is not revenue.")),
    "invoices": ("Invoice", (
        "A row in invoices: one bill to a billing entity for one service month. "
        "Certified meaning of 'Revenue' (owner: Finance, Revenue Accounting): recognised "
        "revenue, net of refunds and credits. Revenue for a period = sum of "
        "invoices.amount for non-void invoices (status IN ('paid', 'open')) whose "
        "period_start falls in the period, minus sum of refunds.amount for refunds with "
        "status = 'processed' whose created_at falls in the period (both kind = 'refund' "
        "and kind = 'credit'). Revenue is attributed to the service month (period_start), "
        "not the issue date. Revenue for a billing entity or account restricts both parts "
        "to that entity's invoices and the refunds on them. Not revenue: orders.amount "
        "(Bookings), gross invoiced amount, or cash collected.")),
    "refunds": ("Refund", (
        "A row in refunds: money given back against an invoice. kind = 'refund' is a cash "
        "refund and kind = 'credit' a credit note; both are refunds. Only status = "
        "'processed' refunds count, and they reduce revenue in the month of created_at, "
        "whatever month the invoice covered. Rejected refunds count for nothing.")),
    "licence_seats": ("Licence Seat", (
        "A licence seat owned by an account (licence_seats.customer_id is an account id), "
        "optionally assigned to a user. Seat holder (owner: Sales Operations): a user with "
        "a seat currently assigned, status = 'assigned' with a non-null user_id. This is "
        "what Sales calls an 'active user', but it is not an active user.")),
    "logins": ("Login", (
        "A row in logins: one user signing in. Certified meaning of 'Active user' (owner: "
        "Product Analytics, agreed with Finance): a user who logged in during the last 30 "
        "days. Active users as of a date D: distinct logins.user_id with logged_in_at >= "
        "D - 29 days and logged_in_at < D + 1 day, the 30 calendar days ending on and "
        "including D. Active users for a month or quarter: active users as of its last "
        "day. A user who merely has a seat assigned is not an active user.")),
    "users": ("User", "A row in users: a person with a login, belonging to one account."),
}

# (table, column) -> corrected description, where the draft was wrong or ambiguous
COLUMNS: dict[tuple[str, str], str] = {
    ("orders", "customer_id"):
        "The account (accounts.id) that signed the order. In orders, customer_id is an "
        "account id, not a billing entity.",
    ("licence_seats", "customer_id"):
        "The account (accounts.id) that owns the seat. In licence_seats, customer_id is an "
        "account id, not a billing entity.",
    ("invoices", "customer_id"):
        "The billing entity (billing_entities.id) billed. In invoices, customer_id is a "
        "billing entity id, which is the certified customer.",
    ("invoices", "id"): "Uniquely identifies an invoice; refunds.invoice_id points here.",
    ("invoices", "status"):
        "Invoice state: paid, open or void. Non-void invoices (paid or open) count for "
        "revenue and customers; void invoices count for nothing.",
    ("invoices", "period_start"):
        "First day of the service month the invoice covers. Revenue and customers are "
        "attributed to this month, not to issued_at.",
    ("invoices", "issued_at"):
        "When the invoice was issued. Not used to attribute revenue (use period_start).",
    ("orders", "status"):
        "Order state: signed, pending or cancelled. Only signed orders are bookings.",
    ("orders", "signed_at"):
        "When the order was signed; null for pending and cancelled orders. Bookings are "
        "attributed to this month.",
    ("orders", "amount"): "Booked contract value of the order (Bookings), not revenue.",
    ("billing_entities", "id"):
        "Uniquely identifies a billing entity; invoices.customer_id and "
        "orders.billing_entity_id point here.",
    ("billing_entities", "account_id"): "The account (accounts.id) that owns this entity.",
    ("billing_entities", "status"):
        "Administrative state of the legal entity (active or closed). Does not decide "
        "whether it is a customer.",
    ("logins", "id"): "Uniquely identifies one login event.",
    ("logins", "user_id"): "The user (users.id) who logged in.",
    ("users", "id"): "Uniquely identifies a user; logins.user_id and licence_seats.user_id "
                     "point here.",
    ("users", "account_id"): "The account (accounts.id) the user belongs to.",
}

# table -> SQL attributes (name, description, expression). Generic shapes from the
# definitions, verified to run on the DuckDB file before they are created.
SQL_ATTRIBUTES: dict[str, list[tuple[str, str, str]]] = {
    "invoices": [(
        "Revenue by month",
        "Certified revenue per calendar month: non-void invoice amounts by period_start "
        "month, minus processed refunds (refunds and credits) by created_at month. For "
        "another period, apply the same two date filters to that period.",
        "SELECT month, SUM(amount) AS revenue FROM ("
        "SELECT date_trunc('month', period_start) AS month, amount FROM invoices "
        "WHERE status IN ('paid', 'open') "
        "UNION ALL SELECT date_trunc('month', created_at) AS month, -amount AS amount "
        "FROM refunds WHERE status = 'processed') AS movements GROUP BY month",
    )],
    "billing_entities": [(
        "Customers",
        f"Certified customer count with no period: distinct billing entities with a "
        f"non-void invoice ever. For a period, also require period_start in the period. "
        f"{NON_VOID}",
        "SELECT COUNT(DISTINCT customer_id) AS customers FROM invoices "
        "WHERE status IN ('paid', 'open')",
    ), (
        "Customer first invoice month",
        "Each customer's earliest non-void invoice month. New customers in a period are "
        "the billing entities whose first_period falls in it.",
        "SELECT customer_id AS billing_entity_id, MIN(period_start) AS first_period "
        "FROM invoices WHERE status IN ('paid', 'open') GROUP BY customer_id",
    )],
    "logins": [(
        "Active users",
        "Certified active users as of a date D: distinct users with a login in the 30 "
        "days ending on and including D. Shown for D = current_date; replace it with D. "
        "For a month or quarter, D is its last day.",
        "SELECT COUNT(DISTINCT user_id) AS active_users FROM logins "
        "WHERE logged_in_at >= current_date - INTERVAL 29 DAY "
        "AND logged_in_at < current_date + INTERVAL 1 DAY",
    )],
    "orders": [(
        "Bookings by month",
        "Bookings (Sales Operations): signed order value by month of signed_at. Not "
        "revenue.",
        "SELECT date_trunc('month', signed_at) AS month, SUM(amount) AS bookings "
        "FROM orders WHERE status = 'signed' GROUP BY month",
    )],
    "licence_seats": [(
        "Seat holders",
        "Seat holders (Sales Operations): users with a seat currently assigned. Not "
        "active users.",
        "SELECT COUNT(DISTINCT user_id) AS seat_holders FROM licence_seats "
        "WHERE status = 'assigned' AND user_id IS NOT NULL",
    )],
}


def _data(payload: Any) -> Any:
    return payload["data"] if isinstance(payload, dict) and "data" in payload else payload


def _term_tables(http: Any, term: dict[str, Any]) -> set[str]:
    columns = _data(get(http, f"/api/terms/{term['id']}/column-attributes"))
    return {c["primary_column"]["table_name"] for c in columns}


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--apply", action="store_true")
    args = parser.parse_args()

    # Positive check first: every expression runs on the data and returns rows.
    with duckdb.connect(str(DB), read_only=True) as con:
        for table, attrs in SQL_ATTRIBUTES.items():
            for name, _, expression in attrs:
                rows = con.execute(expression).fetchall()
                if not rows:
                    raise SystemExit(f"{name} returned no rows")
                print(f"checked  {table}: {name!r} -> {len(rows)} row(s), e.g. {rows[0]}")

    http = session()
    terms = get(http, "/api/terms")["terms"]
    by_table: dict[str, dict[str, Any]] = {}
    for term in terms:
        tables = _term_tables(http, term)
        if len(tables) != 1:
            raise SystemExit(f"term {term['name']!r} spans {tables}; review by hand")
        table = tables.pop()
        if table in by_table:
            raise SystemExit(f"terms {by_table[table]['name']!r} and {term['name']!r} both "
                             f"cover {table}; review by hand")
        by_table[table] = term
    missing = TERMS.keys() - by_table.keys()
    if missing:
        raise SystemExit(f"no drafted term for tables {sorted(missing)}")
    unknown = {k for k in COLUMNS if k[0] not in by_table}
    if unknown:
        raise SystemExit(f"column edits for unknown tables: {unknown}")

    def write(method: str, path: str, body: dict[str, Any]) -> None:
        print(f"{'apply' if args.apply else 'would'}  {method} {path} {body}")
        if args.apply:
            response = http.request(method, path, json=body)
            if response.status_code >= 400:
                raise SystemExit(f"{method} {path}: {response.status_code} {response.text}")

    for table, (name, description) in TERMS.items():
        term = by_table[table]
        write("PATCH", f"/api/terms/{term['id']}", {
            "name": name, "description": description,
            "name_certified": True, "description_certified": True})
        for column in _data(get(http, f"/api/terms/{term['id']}/column-attributes")):
            key = (table, column["source_column"])
            body: dict[str, Any] = {"certified": True}
            if key in COLUMNS:
                body["description"] = COLUMNS[key]
            write("PATCH", f"/api/terms/{term['id']}/column-attributes/{column['id']}", body)
        existing = {a["name"] for a in _data(get(http, f"/api/terms/{term['id']}/sql-attributes"))}
        for attr_name, attr_description, expression in SQL_ATTRIBUTES.get(table, []):
            if attr_name in existing:
                print(f"exists   {attr_name!r}")
                continue
            write("POST", "/api/sql-attributes", {
                "name": attr_name, "description": attr_description, "expression": expression,
                "term_id": term["id"], "source": "manual"})
        ours = {a[0] for a in SQL_ATTRIBUTES.get(table, [])}
        for attr in _data(get(http, f"/api/terms/{term['id']}/sql-attributes")):
            if attr["name"] in ours and not attr["certified"]:
                write("PATCH", f"/api/sql-attributes/{attr['id']}", {"certified": True})


if __name__ == "__main__":
    main()
