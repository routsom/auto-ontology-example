#!/usr/bin/env bash
# Run a command with the policy gate in front of Auto Ontology's MCP server:
# the portcullis edge on 127.0.0.1:8080 and its credential broker on
# 127.0.0.1:8090. Needs the MCP server running (wrap this in with_mcp.sh) and
# portcullis built (scripts/fetch_portcullis.sh).
#
# Every key is generated for this run and lives only in this process's
# environment and a private temporary directory, deleted on exit. The command
# gets MCP_GATE_URL and PORTCULLIS_TOKEN_AGENT; it never sees an Auto Ontology
# credential.
set -euo pipefail

ROOT="$(cd "$(dirname "$0")/.." && pwd)"
PORTCULLIS="$ROOT/vendor/portcullis/target/release/portcullis"
cd "$ROOT"
if [ ! -x "$PORTCULLIS" ]; then
  echo "portcullis is not built; run scripts/fetch_portcullis.sh" >&2
  exit 1
fi

RUN="$(mktemp -d)"
chmod 700 "$RUN"
PIDS=()
cleanup() {
  for pid in "${PIDS[@]}"; do kill "$pid" 2>/dev/null || true; done
  rm -rf "$RUN"
}
trap cleanup EXIT

key() { openssl rand -hex 32; }
PORTCULLIS_STORE_PASSPHRASE="$(key)"
PORTCULLIS_BROKER_KEY="$(key)"
PORTCULLIS_SESSION_SECRET="$(key)"
PORTCULLIS_TOKEN_AGENT="$(key)"
export PORTCULLIS_STORE_PASSPHRASE PORTCULLIS_BROKER_KEY PORTCULLIS_SESSION_SECRET \
  PORTCULLIS_TOKEN_AGENT

quiet() { # run a command; show its output only if it fails
  local out
  out="$("$@" 2>&1)" || { echo "$out" >&2; return 1; }
}
uv run python -m gate.credential "$RUN"
quiet "$PORTCULLIS" secret init --config "$RUN/broker.toml"
quiet "$PORTCULLIS" secret put --config "$RUN/broker.toml" auto_ontology_refresh \
  <"$RUN/refresh_token"
rm -f "$RUN/refresh_token"

mkdir -p results
"$PORTCULLIS" broker --config "$RUN/broker.toml" >"$RUN/broker.log" 2>&1 &
PIDS+=($!)
"$PORTCULLIS" serve --config gate/portcullis.toml >"$RUN/edge.log" 2>&1 &
PIDS+=($!)

for port in 8090 8080; do
  ready=""
  for _ in $(seq 1 50); do
    if curl -s -o /dev/null "http://127.0.0.1:$port/"; then ready=1; break; fi
    sleep 0.2
  done
  if [ -z "$ready" ]; then
    echo "gate: nothing listening on 127.0.0.1:$port; logs follow" >&2
    cat "$RUN/broker.log" "$RUN/edge.log" >&2
    exit 1
  fi
done
echo "gate: edge on 127.0.0.1:8080, broker on 127.0.0.1:8090"

MCP_GATE_URL="http://127.0.0.1:8080/mcp" "$@"
