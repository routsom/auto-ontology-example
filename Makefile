.PHONY: data test lint eval-baseline

# Later phases add: setup, eval-ontology, report.

data:
	uv run python -m data.generate

test:
	uv run pytest -q

lint:
	uv run ruff check .

# The schema-only arm. Needs DEFAULT_MODELS_API_KEY in .env. Pass REPEATS=3 for more runs.
eval-baseline: data
	uv run python -m eval.run_eval --arm baseline --repeats $(or $(REPEATS),1)
