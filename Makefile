.PHONY: data test lint

# Later phases add: setup, eval-baseline, eval-ontology, report.

data:
	uv run python -m data.generate

test:
	uv run pytest -q

lint:
	uv run ruff check .
