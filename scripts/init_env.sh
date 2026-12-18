#!/usr/bin/env bash
# Adds the local Auto Ontology settings to .env, generating any secret that is
# missing. Never prints a value. Safe to run again: existing keys are kept.
set -euo pipefail

cd "$(dirname "$0")/.."
ENV_FILE=.env

if [[ ! -f "$ENV_FILE" ]]; then
  echo "error: .env not found. Copy .env.example to .env and set DEFAULT_MODELS_API_KEY." >&2
  exit 1
fi
if ! grep -Eq '^DEFAULT_MODELS_API_KEY=nvapi-' "$ENV_FILE" \
   || grep -Eq '^DEFAULT_MODELS_API_KEY=nvapi-your-api-key-here$' "$ENV_FILE"; then
  echo "error: set DEFAULT_MODELS_API_KEY in .env to your nvapi- key first." >&2
  exit 1
fi

secret() { openssl rand -hex 24; }

add() {  # add KEY VALUE, only if KEY is not already set
  if ! grep -Eq "^$1=" "$ENV_FILE"; then
    printf '%s=%s\n' "$1" "$2" >> "$ENV_FILE"
    echo "added $1"
  fi
}

if ! grep -q '^# --- Local Auto Ontology' "$ENV_FILE"; then
  printf '\n# --- Local Auto Ontology (written by scripts/init_env.sh) ---\n' >> "$ENV_FILE"
fi
add POSTGRES_HOST localhost
add POSTGRES_PORT 55432
add POSTGRES_USER postgres
add POSTGRES_PASSWORD "$(secret)"
add POSTGRES_DATABASE auto_ontology
add CONNECTION_STRINGS duckdb:///data/northwind.duckdb
add APP_URL http://localhost:3000
add AUTO_ONTOLOGY_MCP_PUBLIC_URL http://localhost:3003
add INGESTION_SERVICE_URL http://localhost:3002
add AUTO_ONTOLOGY_ADMIN_EMAIL admin@northwind.example
add AUTO_ONTOLOGY_ADMIN_PASSWORD "$(secret)"
add AUTH_SECRET "$(openssl rand -hex 32)"
add PGADMIN_EMAIL admin@northwind.example
add PGADMIN_PASSWORD "$(secret)"
chmod 600 "$ENV_FILE"
