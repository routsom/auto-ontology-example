.PHONY: setup up down data test lint eval-baseline eval-ontology report gate gate-demo

# Docker Compose for NVIDIA's stack plus our localhost-only override.
COMPOSE = NORTHWIND_DATA_DIR=$(CURDIR)/data docker compose -p auto-ontology-example \
	--project-directory vendor/auto-ontology \
	-f vendor/auto-ontology/docker-compose.yml -f compose.local.yml

# Fetch the pinned Auto Ontology, fill local settings into .env, build the data
# and start the stack. Needs Docker and a .env with DEFAULT_MODELS_API_KEY.
setup:
	scripts/fetch_nvidia.sh
	scripts/init_env.sh
	ln -sf ../../.env vendor/auto-ontology/.env
	uv sync
	$(MAKE) data
	$(MAKE) up

up:
	$(COMPOSE) up -d --build --wait

down:
	$(COMPOSE) down

data:
	uv run python -m data.generate

test:
	uv run pytest -q

lint:
	uv run ruff check .

# The schema-only arm. Needs DEFAULT_MODELS_API_KEY in .env. Pass REPEATS=3 for more runs.
eval-baseline: data
	uv run python -m eval.run_eval --arm baseline --repeats $(or $(REPEATS),1)

# The ontology arm. Needs the stack from `make setup`, compiled and certified
# (see results/certification_log.md). Starts NVIDIA's MCP server for the run.
# GATE=1 sends the agent's MCP calls through the policy gate (`make gate` first);
# those runs go to results/ontology-gated/, so `make report` ignores them.
eval-ontology: data
	scripts/with_mcp.sh $(if $(GATE),scripts/with_gate.sh) \
		uv run python -m eval.run_eval --arm ontology --repeats $(or $(REPEATS),1) $(ARGS)

# Optional: fetch and build the policy gate (routsom/portcullis). Needs Rust.
gate:
	scripts/fetch_portcullis.sh

# One allowed and one refused tool call through the gate, with its audit log.
gate-demo:
	scripts/with_mcp.sh scripts/with_gate.sh uv run python -m gate.demo

# results/REPORT.md from the latest run of each arm.
report:
	uv run python -m eval.report
