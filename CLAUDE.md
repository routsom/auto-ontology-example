# CLAUDE.md: auto-ontology-example

## Goal

Build one small, reproducible example of how NVIDIA Auto Ontology (Apache 2.0, https://github.com/NVIDIA/auto-ontology) stops an agent returning the right SQL with the wrong number.

The example must answer one question with measured evidence: on the same model and the same database, does an agent that reads a certified ontology get more business questions right than one given only the schema, and does it refuse the questions the data cannot answer?

This repo backs Edition 39 of "Beyond MVP: Engineering AI Systems at Scale". Published claims must come from runs in this repo and nowhere else.

## Ground rules

1. **Read before you build.** Before writing any setup code, read the current README, DEPLOYMENT.md, `.env.example`, the MCP docs and `skills/nvidia-ontology-setup/SKILL.md` in the NVIDIA repo. Do not rely on this file for install steps, ports, tool names or variable names. If they differ from what is written here, the NVIDIA repo wins, and you note the difference in `NOTES.md`.
2. **Pin the version.** Use release v1.3.0 (24 November 2026) unless the user says otherwise. Record the exact tag and commit in `NOTES.md`.
3. **Do not vendor NVIDIA code.** `scripts/fetch_nvidia.sh` clones it at the pinned tag into `vendor/` (git-ignored). Keep the Apache 2.0 attribution in the README. NVIDIA is not accepting external code contributions, so nothing here is a patch or pull request to their repo.
4. **No secrets in git.** API keys and connection strings live in `.env` (git-ignored). Commit only `.env.example`.
5. **Synthetic data only.** No real customer or company data, ever.
6. **Keep the services private.** The ingestion ports have no authentication of their own according to the NVIDIA README. Bind them to localhost.
7. **Say what was and was not measured.** No accuracy claim in the README or the write-up unless a run in `results/` backs it. Report the sample size and a confidence interval, not just a percentage.
8. **Ask before anything irreversible or external:** pushing to GitHub, creating a repo, or sending data to a hosted service. The README notes that predictive questions upload tables to a third party service (KumoRFM). Leave that feature off.

## The scenario

A fictional subscription software company, "Northwind Cloud", with one DuckDB file and three business terms that two teams define differently.

| Term | Finance definition | Sales definition |
|---|---|---|
| Revenue | Recognised revenue, net of refunds and credits | Booked contract value at signing |
| Customer | Billing entity (one per invoice account) | Account (can own several billing entities) |
| Active user | Logged in during the last 30 days | Has a licence seat assigned |

Build `data/northwind.duckdb` from a seeded generator (`data/generate.py`, fixed random seed, deterministic output). Requirements:

- At least five tables, for example `orders`, `invoices`, `refunds`, `accounts`, `billing_entities`, `licence_seats`, `logins`.
- Column names that are plausible but ambiguous (`amount`, `status`, `customer_id`), so the schema alone does not say which definition applies.
- Enough rows that the definitions give visibly different totals for the same month.
- A `data/DEFINITIONS.md` stating the certified definition for each term and its owner. This is the ground truth the ontology is certified against.

## Question set

Write `eval/questions.json` with 40 questions in four groups of ten. Each has an id, the question text, a group, the gold SQL, and for group D the expected outcome `refuse`.

- **A. Unambiguous.** Counts and sums where there is one sensible reading. These check the agent works at all.
- **B. Definition-sensitive.** "What was revenue last June?", "How many customers do we have?", "How many active users in Q3?". The certified definition decides the answer.
- **C. Cross-table.** Needs correct joins, for example revenue by billing entity net of refunds.
- **D. Unanswerable.** Questions the data cannot answer, for example ad spend or employee headcount. The correct behaviour is a refusal, not an invented number.

Gold SQL must be written by hand against `DEFINITIONS.md`, and a second pass must check every gold query runs and returns non-empty results (except group D).

## Build order

Work in phases. Stop and report after each one, and do not start the next until the user agrees.

**Phase 0: Plan.** Write `NOTES.md` with the pinned version, the install route you chose from the NVIDIA docs, which model endpoint you will use (the default setup needs an NVIDIA API key, so check whether another endpoint can be configured and say so), and what could go wrong.

**Phase 1: Data and questions.** Generate the database, `DEFINITIONS.md` and `eval/questions.json`. Add tests that the generator is deterministic and that every gold query executes.

**Phase 2: Baseline.** Build `eval/run_eval.py` with a deterministic checker: execute the agent's SQL and the gold SQL against the same DuckDB file and compare result sets (order-insensitive, numeric tolerance stated in code). No model judges anything. Run the **schema-only arm**: the question plus a schema dump, no tools, one model, fixed temperature. Save raw outputs to `results/`.

**Phase 3: Ontology arm.**

1. Run Auto Ontology locally from the pinned release, using the route in `NOTES.md`.
2. Connect it to `northwind.duckdb` and let it draft terms.
3. Certify the terms against `DEFINITIONS.md`. **This is a human step in the NVIDIA design.** Do the review honestly: record in `results/certification_log.md` which drafts were correct, which you edited, and which you rejected. Do not edit the ontology to match the question set. If a term is wrong, fix it against `DEFINITIONS.md` and log it.
4. Run the **ontology arm** with the same model and settings as the baseline. The agent gets only the question and reaches the ontology through the MCP server. Use `check_answerable` and `ask_question` where the docs describe them.
5. Keep the arms comparable. If you give one arm exemplars or value hints, give the other the same, or say clearly which ones differ.

**Phase 4: Report.** `eval/report.py` produces `results/REPORT.md` with, for each arm and each group A to D: pass count, n, pass rate and the lower bound of the 95% Wilson interval. List the questions the ontology fixed and the ones it broke. State the cost and latency per question if the logs allow it.

**Phase 5 (optional, ask first): a gate.** Show a deterministic policy check in front of the agent's tool calls using `routsom/portcullis`, so a model is never the only gate on an action. Read that repo's README first. Only use what it actually provides, and note that its own docs say it needs an independent security review and works in a Linux sandbox only. Skip this phase if it does not fit cleanly.

## What the example must show

- The same question gives different answers across the two arms for group B, and the ontology arm matches the certified definition.
- Group D questions: record whether each arm refuses or invents a number. Report this separately, because a refusal counted as a failure would hide the point.
- Failures. Include at least a short section on where the ontology arm still got it wrong and why (a bad draft, an uncertified term, a join the layer did not capture).

## Definition of done

- `make setup`, `make data`, `make eval-baseline`, `make eval-ontology` and `make report` work from a clean clone, given a `.env`.
- `pytest` passes, including the determinism test and the gold-SQL test.
- `README.md` states what this is, the pinned versions, how to reproduce, the results table copied from `results/REPORT.md`, and a "Limits" section.
- The Limits section says at least: 40 questions is a small sample; one synthetic company; one model; the author certified the ontology, which is a conflict of interest; results may not carry over to a real warehouse.
- `git status` is clean of secrets and of vendored code.

## Style

Python 3.11+, type hints, `ruff` clean, small modules. Commit messages in plain English, one change per commit. No marketing language in the README. Write numbers with their sample size.

## Do not

- Do not claim an accuracy figure that is not in `results/`.
- Do not tune the questions or the ontology after seeing the results to improve the score. If you change either, rerun both arms and record the change in `NOTES.md`.
- Do not run NVIDIA's own benchmark datasets here. This repo is about a small, inspectable example.
- Do not create or push to a GitHub repo without the user's say-so.
