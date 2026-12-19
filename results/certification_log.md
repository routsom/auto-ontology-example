# Certification log

How the Auto Ontology draft was reviewed and certified against
`data/DEFINITIONS.md` before the ontology arm ran. Done on 2026-12-18 by the
repo author, who also wrote the definitions and the questions (a conflict of
interest; see the README's Limits).

- Auto Ontology `v1.3.0` (`25318762`), Docker Compose, NVIDIA-hosted
  `nvidia/nemotron-3.5-lightning-30b-a3b` for compilation.
- The draft, as compiled and before any edit: `ontology_snapshot/draft_terms.json`
  and `ontology_snapshot/draft_ossie.yaml`.
- The certified result: `ontology_snapshot/certified_terms.json`,
  `ontology_snapshot/certified_native.yaml` (NVIDIA's native export, which
  includes SQL attributes) and `ontology_snapshot/certified_ossie.yaml` (Ossie
  export, which in this version leaves SQL attributes out).
- Every edit is in `scripts/certify.py` and was applied with
  `scripts/certify.py --apply`; the request log is
  `ontology_snapshot/certify_apply.log`.

## Rules followed

- Each edit comes from `DEFINITIONS.md`, or fixes a description the data shows
  is wrong. None was written from the question set or its gold SQL.
- SQL attributes are generic (per month, or "ever"), not answers to any
  question. Each was run on `northwind.duckdb` before it was created.
- The ontology was not tested with any of the 40 eval questions before the run.
  Two probe questions outside the set checked the plumbing only ("How many
  licence seats have been revoked?" and "How many orders are still pending?");
  both came back correct, and nothing was changed because of them.
- Only NVIDIA's public write API was used. It can rename and describe terms,
  describe columns, create SQL attributes and set the certified flags. It
  cannot create new terms or relationships (that needs a model import, which
  was not used).

## What compilation drafted

One term per table, 8 in all, with 44 described columns, 3 inferred
relationships (`orders.billing_entity_id`, `refunds.invoice_id`,
`licence_seats.user_id`) and **no SQL attributes**. Compilation took 500 s.

The draft had **no Revenue, Customer, Active user, Bookings or Seat holder
term or SQL**. Every `customer_id` was described only as "identifies the
customer", which is the ambiguity this example is about.

## Terms

| Table | Drafted name | Verdict | Certified name | Why |
| --- | --- | --- | --- | --- |
| accounts | Account | edited | Account | Draft description generic. Added the Sales Operations definition and that an account is not a customer. |
| billing_entities | Billing Entity | edited | Billing Entity | Added the certified Customer definition (a billing entity), customers in a period, new customers, and that `status` does not decide it. |
| orders | Contract | edited, renamed | Order | `DEFINITIONS.md` calls the row an Order. Added Bookings (signed, by `signed_at`) and that bookings are not revenue. |
| invoices | Invoice | edited | Invoice | Draft "Core invoice record". Added the certified Revenue definition. |
| refunds | Refund Transaction | edited, renamed | Refund | Draft description empty. Added refund vs credit, processed only, by `created_at`. |
| licence_seats | Licence Seat | edited | Licence Seat | Draft description empty. Added Seat holder and that it is not an active user. |
| logins | User Login | edited, renamed | Login | Added the certified Active user definition (30 days ending on D). |
| users | User Record | edited, renamed | User | Plain meaning. |

None was rejected: each drafted term is a real table with a plain meaning.
All 8 term names and descriptions were then certified.

## Columns

44 drafted column descriptions were read. 27 were accepted unchanged and
certified. 17 were edited, then certified:

| Column | Draft problem | Verdict |
| --- | --- | --- |
| `orders.customer_id` | "identifies the customer" | edited: an account id |
| `licence_seats.customer_id` | "identifies the customer" | edited: an account id |
| `invoices.customer_id` | "identifies the customer" | edited: a billing entity id, the certified customer |
| `invoices.id` | "identifies the refund linked to the invoice" (wrong) | edited |
| `invoices.status` | correct values, no meaning | edited: non-void = paid or open |
| `invoices.period_start` | format only | edited: the service month revenue is attributed to |
| `invoices.issued_at` | format only | edited: not used for revenue |
| `orders.status` | "signed or pending"; misses `cancelled` (wrong) | edited |
| `orders.signed_at` | format only | edited: null when not signed; bookings month |
| `orders.amount` | "contract value" | edited: bookings, not revenue |
| `billing_entities.id` | "associated with each order" (misleading) | edited |
| `billing_entities.account_id` | "customer or account" (ambiguous) | edited: an account id |
| `billing_entities.status` | operational state | edited: administrative, not customer status |
| `logins.id` | "values 1 through 5" (wrong) | edited |
| `logins.user_id` | example values only | edited: the user |
| `users.id` | "assigns that user to a licence seat" (wrong) | edited |
| `users.account_id` | "the account" | edited: an account id |

## SQL attributes added

All six are generic shapes taken from `DEFINITIONS.md`, created with
`source = manual` and certified.

| Term | Name | What it computes |
| --- | --- | --- |
| Invoice | Revenue by month | non-void invoices by `period_start` month minus processed refunds by `created_at` month |
| Billing Entity | Customers | distinct billing entities with a non-void invoice ever |
| Billing Entity | Customer first invoice month | each billing entity's earliest non-void invoice month |
| Login | Active users | distinct users with a login in the 30 days ending on `current_date` (to be replaced by D) |
| Order | Bookings by month | signed order value by `signed_at` month |
| Licence Seat | Seat holders | distinct users with an assigned seat |

The "Customers" attribute's result (144) is the certified answer to "How many
customers do we have?", one of the 40 questions. That is unavoidable when the
definition has no period: certifying the term computes the answer. It is
recorded here so the reader can discount it.

## Gaps left open

- **Relationships.** Only 3 of the joins were inferred. `invoices.customer_id`
  to `billing_entities`, `orders.customer_id` and `licence_seats.customer_id`
  to `accounts`, `billing_entities.account_id` and `users.account_id` to
  `accounts`, `invoices.order_id` to `orders` and `logins.user_id` to `users`
  are not semantic links. The public API cannot add them; they are stated in
  the column descriptions instead.
- **Why so few joins:** during compilation the foreign-key selection step
  (`FkHitSelection`) failed 4 times. NVIDIA's hosted endpoint rejected the
  structured-output request (`unknown field guided_json`), and Auto Ontology
  fell back. This is v1.3.0 with its default model and endpoint, unmodified.
- **Separate terms for the Sales meanings.** `DEFINITIONS.md` keeps Bookings and
  Seat holder as separately named terms. Without a create-term endpoint, they
  are SQL attributes on the Order and Licence Seat terms, with the definitions
  in the term descriptions.
- **"Active users" is not parameterised.** The SQL attribute counts the 30
  days ending on `current_date`, while the certified definition takes a date
  D. Auto Ontology takes a SQL attribute as one fixed query, so the attribute is a
  template and the Login term's description states how to apply it to D.
  Questions about a past date or month (B07, B08, C07) depend on the agent
  doing that substitution. Recorded after the run, from the review; not
  changed.
- **Certification is a flag, not a workflow.** NVIDIA's docs say the certified
  fields are not an atomic review or promotion system; this log is the review
  record.
