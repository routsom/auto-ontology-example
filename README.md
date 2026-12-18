# auto-ontology-example

A small, reproducible test of one question:

> On the same model and the same database, does an agent that reads a
> certified ontology answer more business questions correctly than one given
> only the schema, and does it refuse the questions the data cannot answer?

The ontology comes from [NVIDIA Auto Ontology](https://github.com/NVIDIA/auto-ontology)
(Apache 2.0). This repo backs Edition 39 of "Beyond MVP: Engineering AI
Systems at Scale". Every number published from it must come from a run saved
in `results/`.

## Status

| Phase | What | State |
| --- | --- | --- |
| 0 | Plan: pinned version, install route, model, risks (`NOTES.md`) | done |
| 1 | Synthetic data, certified definitions, 40 questions with gold SQL | done |
| 2 | Eval harness and the schema-only (baseline) arm | done; run in `results/baseline/` |
| 3 | Auto Ontology running locally, certified, and the ontology arm | certified (`results/certification_log.md`); arm running |
| 4 | Report (`results/REPORT.md`) | `eval/report.py` written; waits for the ontology run |
| 5 | Optional policy gate | not started, ask first |

**No comparison yet.** The baseline has run; the ontology arm has not finished. Nothing in this README is a measured claim.

## The scenario

"Northwind Cloud" is a fictional subscription software company. Its Finance
and Sales teams use three words differently:

| Term | Finance (certified) | Sales |
| --- | --- | --- |
| Revenue | Recognised revenue, net of refunds and credits | Booked contract value at signing |
| Customer | Billing entity | Account (can own several billing entities) |
| Active user | Logged in during the last 30 days | Has a licence seat assigned |

The schema does not say which one applies: `customer_id` points at an account
in `orders` but at a billing entity in `invoices`, and `amount` and `status`
appear everywhere. On this data the readings disagree, for example revenue for
June 2026 is 441,744 (Finance) against 913,692 (Sales bookings).

`data/DEFINITIONS.md` holds the certified definitions. It is the ground truth
for the gold SQL and for certifying the ontology.

## The two arms

- **Baseline:** the model gets the question, the schema (`CREATE TABLE`
  statements) and three sample rows per table. One call, no tools.
- **Ontology:** the same model gets only the question and reaches the data
  through Auto Ontology's MCP tools (`check_answerable`, `ask_question`, and
  the term lookups), at most 12 tool calls. `check_readiness` is not offered,
  because it wrongly reports "no database connection" for a DuckDB file
  connected through `CONNECTION_STRINGS` (see `NOTES.md`).

Both arms end with the same JSON answer: either one SQL query or a refusal.
Neither gets exemplars or the definitions.

## How answers are scored

No model judges anything. `eval/checker.py` runs the agent's SQL and the gold
SQL on the same DuckDB file and compares the result sets: same rows in any
order, every gold column present among the agent's columns, numbers within
0.01%. For the 10 unanswerable questions, a refusal passes and a returned
number is recorded as "invented". The full rule is in the docstring of
`eval/checker.py`; verdicts are in `eval/scoring.py`.

## Question set

`eval/questions.json`: 40 questions, 10 in each group.

- **A. Unambiguous:** checks the agent works at all.
- **B. Definition-sensitive:** "What was revenue in June 2026?". Each also
  stores the Sales reading, so the report can show which one an agent picked.
- **C. Cross-table:** needs the right joins, e.g. revenue by billing entity net
  of refunds.
- **D. Unanswerable:** ad spend, headcount, NPS and the like. The correct
  answer is a refusal.

Questions name explicit periods ("June 2026"), not "last June", so the gold
answer does not depend on the run date.

## Repository layout

```text
data/generate.py       seeded generator for data/northwind.duckdb
data/DEFINITIONS.md    certified definitions (ground truth)
eval/questions.json    40 questions with hand-written gold SQL
eval/checker.py        result-set comparison
eval/scoring.py        runs agent SQL in a read-only sandbox, assigns a verdict
eval/run_eval.py       runs one arm, writes results/<arm>/<run-id>/
eval/baseline.py       the schema-only arm
scripts/fetch_nvidia.sh  clones Auto Ontology v1.3.0 into vendor/ (git-ignored)
NOTES.md               decisions, deviations, and every change to questions or data
tests/                 pytest suite
```

## Reproduce

Needs [uv](https://docs.astral.sh/uv/). From Phase 3, Docker with Compose v2
and the BuildKit `buildx` plugin (NVIDIA's Dockerfile uses `RUN --mount`), and
about 4 CPUs and 8 GB of memory for the Docker VM.

```bash
make data            # build data/northwind.duckdb (deterministic)
make test            # pytest: determinism, gold SQL, checker, scoring, runner
cp .env.example .env # then put your nvapi- key in DEFAULT_MODELS_API_KEY
make eval-baseline   # baseline arm; REPEATS=3 for three runs
```

```bash
make setup           # fetch Auto Ontology v1.3.0, fill .env, build and start it (localhost only)
```

Then turn on semantic compilation (Settings > Semantic Compilation in the UI at
<http://localhost:3000>, or `PUT /api/configurations/semantic-compilation`),
wait for it to finish, and certify:

```bash
uv run python scripts/certify.py --apply   # the reviewed edits, see results/certification_log.md
make eval-ontology   # ontology arm; REPEATS=3 for three runs
make report          # results/REPORT.md
make down            # stop the stack (keeps its data)
```

Compilation is model-driven, so a fresh compile can draft different terms;
`scripts/certify.py` finds terms by table and stops if the draft does not fit.

## Pinned versions

- NVIDIA Auto Ontology `v1.3.0`, commit `25318762ed36b717b4d87a6826e09ea42fccef3f`
  (released 2026-11-24). Fetched by `scripts/fetch_nvidia.sh`, never committed.
- Model: `nvidia/nemotron-3.5-lightning-30b-a3b` on build.nvidia.com,
  temperature 0, for both arms and inside Auto Ontology.
- DuckDB 1.5.5 (the version in the Auto Ontology image). Python 3.12.

## Data and privacy

All data is synthetic. The baseline arm and Auto Ontology send the synthetic
schema and values to NVIDIA's hosted model API. Auto Ontology's KumoRFM
prediction feature, which uploads tables to a third party, is left off. Local
services will be bound to localhost (see `NOTES.md`).

## Limits

To be completed with the results. At least:

- 40 questions is a small sample; results will be reported with 95% Wilson
  intervals, not just percentages.
- One synthetic company and one model.
- The author wrote the definitions and the questions and certifies the
  ontology, which is a conflict of interest. The questions and definitions are
  committed before any arm runs, and every later change is logged in `NOTES.md`.
- Results may not carry over to a real warehouse.

## License and attribution

The code, data generator, questions and results in this repo are MIT licensed
(`LICENSE`).

NVIDIA Auto Ontology is Copyright NVIDIA Corporation and licensed under the
Apache License 2.0. This repo does not include or modify its code; it clones
the pinned release at setup time. This is not an NVIDIA project.
