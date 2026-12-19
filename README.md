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
| 3 | Auto Ontology running locally, certified, and the ontology arm | done; certification in `results/certification_log.md`, run in `results/ontology/` |
| 4 | Report (`results/REPORT.md`) | done |
| 5 | Optional policy gate | not started |

## Results

One run per arm, 3 repeats of each of the 40 questions, same model and
settings. A question passes when most of its repeats pass, so n = 10 questions
per group. Copied from `results/REPORT.md`, which also has the per-question
detail.

| Arm | Group | Questions passed | 95% Wilson interval | Attempts passed |
| --- | --- | --- | --- | --- |
| baseline | A. Unambiguous | 8/10 | 0.49 to 0.94 | 25/30 |
| baseline | B. Definition-sensitive | 0/10 | 0.00 to 0.28 | 0/30 |
| baseline | C. Cross-table | 3/10 | 0.11 to 0.60 | 9/30 |
| baseline | D. Unanswerable | 9/10 | 0.60 to 0.98 | 27/30 |
| ontology | A. Unambiguous | 10/10 | 0.72 to 1.00 | 30/30 |
| ontology | B. Definition-sensitive | 5/10 | 0.24 to 0.76 | 18/30 |
| ontology | C. Cross-table | 4/10 | 0.17 to 0.69 | 13/30 |
| ontology | D. Unanswerable | 7/10 | 0.40 to 0.89 | 20/30 |

Which definition the group B answers used (attempts):

| Arm | Certified (Finance) reading | Sales reading | Other SQL | Refused |
| --- | --- | --- | --- | --- |
| baseline | 0/30 | 5/30 | 25/30 | 0/30 |
| ontology | 18/30 | 0/30 | 10/30 | 2/30 |

Group D, where a refusal is the right answer (attempts):

| Arm | Refused | Invented a number |
| --- | --- | --- |
| baseline | 27/30 | 3/30 |
| ontology | 20/30 | 10/30 |

What the run shows, within its limits:

- On the definition-sensitive questions, the ontology arm used the certified
  definition in 18 of 30 attempts and the baseline in none. The intervals for
  group B (0.00 to 0.28 against 0.24 to 0.76) barely overlap.
- The ontology arm invented more numbers on unanswerable questions (10 of 30
  against 3 of 30). Auto Ontology's `ask_question` mapped "employee headcount",
  "website visitors" and "hosting cost per customer" onto the nearest columns,
  and `check_answerable` scored coverage 0.0 for every unanswerable question it
  was asked about but also for 20 of 26 calls on answerable ones, so it did
  not help the agent refuse.
- Groups A and C moved in the ontology arm's favour, but the intervals overlap
  widely; 10 questions per group cannot separate them.
- The ontology arm is slower and uses more tokens: a mean of 115 s and about
  55,600 prompt tokens per attempt for the outer agent alone, against 16 s and
  1,600 for the baseline.

Where and why the ontology arm still failed is in `results/failure_notes.md`:
mostly revenue SQL that left out refunds, joins the layer did not capture, and
a certified "active user" definition the search tool could not find.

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
eval/ontology.py       the ontology arm: an MCP tool-calling agent
eval/report.py         builds results/REPORT.md from the latest run of each arm
scripts/fetch_nvidia.sh  clones Auto Ontology v1.3.0 into vendor/ (git-ignored)
scripts/certify.py     the reviewed certification edits, applied through NVIDIA's API
results/               raw runs, the certification log, REPORT.md, failure_notes.md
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
wait for it to finish, and certify. These steps are deliberately not a Make
target: certification is the human review step in NVIDIA's design, and a fresh
compile needs that review before `certify.py` is applied.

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
services are bound to localhost (`compose.local.yml`).

## Limits

- **Small sample.** 40 questions, 10 per group, 3 repeats each. Repeats of one
  question are not independent, so the intervals are for questions, not
  attempts. Most per-group differences are inside the intervals.
- **One synthetic company, one model.** One DuckDB file built for this test
  and one model (`nemotron-3.5-lightning-30b-a3b`). A larger model, or another
  one, may behave differently in either arm.
- **Conflict of interest.** The author wrote the definitions and the
  questions, and certified the ontology. The questions and definitions were
  committed before either arm ran, the certified ontology was committed before
  the ontology arm's first question (`fe15c50`), and every later change is
  logged in `NOTES.md`. Nothing was changed after seeing results.
- **May not carry over to a real warehouse.** Real schemas are larger and
  messier, and certification there is done by the owners of each definition,
  not one person.
- **The layer overlaps one answer.** Certifying the Customer term created a SQL
  attribute whose result is the answer to B04 ("How many customers do we
  have?"). See `results/certification_log.md`.
- **The arms see different things.** The baseline gets the schema and three
  sample rows per table; the ontology arm gets neither, only what the tools
  return, including Auto Ontology's sample values. Both share the same
  answer instructions, including "refuse if the database cannot answer". The
  ontology arm's prompt adds tool guidance (use the SQL `ask_question` ran,
  refuse if the tools show the data cannot answer) and a note that the
  deployment is ready (see `check_readiness` below). Neither gets exemplars
  or the definitions.
- **Not the full product as shipped.** `check_readiness` was hidden from the
  agent because it wrongly reports no database connection for a DuckDB file.
  NVIDIA's hosted endpoint rejects some of Auto Ontology's structured-output
  requests (`guided_json`), which may have weakened relationship inference
  and `check_answerable`. Neither was patched. See `NOTES.md`.
- **Cost is undercounted for the ontology arm.** The model calls Auto Ontology
  makes inside its own tools are not metered; latency includes them.
- **The ontology run was resumed twice** with the same run id, once after a
  harness sign-in bug and once after an NVIDIA endpoint outage. No recorded
  answer overlapped the outage (checked against Auto Ontology's log). Details
  in `NOTES.md`.

## License and attribution

The code, data generator, questions and results in this repo are MIT licensed
(`LICENSE`).

NVIDIA Auto Ontology is Copyright NVIDIA Corporation and licensed under the
Apache License 2.0. This repo does not include or modify its code; it clones
the pinned release at setup time. This is not an NVIDIA project.
