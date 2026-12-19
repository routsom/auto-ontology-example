# Contributing

Thanks for your interest. This repo is a small, inspectable experiment, so
contributions are judged on whether they keep the measurement honest.

## Ground rules

- **No tuning to the score.** Do not change `eval/questions.json`,
  `data/DEFINITIONS.md`, the generator or the certified ontology to improve a
  result. If a change to any of them is needed (for example, a wrong gold
  query), rerun both arms and record the change and why in `NOTES.md`.
- **No claim without a run.** Any number in the README must come from a run
  committed under `results/`, with its sample size and interval.
- **Synthetic data only.** Never add real customer or company data.
- **No secrets.** Keys live in `.env`, which is git-ignored. Only
  `.env.example` is committed.
- **Do not vendor NVIDIA code.** `scripts/fetch_nvidia.sh` clones the pinned
  release into `vendor/` (git-ignored).

## Development

```bash
uv sync
make data    # build data/northwind.duckdb
make test    # pytest
make lint    # ruff
```

Python 3.11+, type hints, `ruff` clean, small modules. Add or update a test
for behaviour you change. Tests must not call external services.

## Pull requests

- One change per pull request, described in plain English.
- Say whether the change could affect results. If it could, include the new
  runs or say why a rerun is not needed.
- CI (tests and lint) must pass.

## Good first contributions

- Run the experiment with another model and report it in an issue.
- Add questions in a new file with their gold SQL. The committed set stays
  fixed so earlier results remain comparable.
- Improve the failure analysis or the report.
