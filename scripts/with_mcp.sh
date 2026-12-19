#!/usr/bin/env bash
# Run a command while NVIDIA's MCP server (from the pinned checkout) listens on
# 127.0.0.1:3003, pointed at the local Auto Ontology web app. Stops it after.
set -euo pipefail

ROOT="$(cd "$(dirname "$0")/.." && pwd)"
LOG="$ROOT/results/mcp_server.log"
mkdir -p "$ROOT/results"

# AUTO_ONTOLOGY_MCP_TIMEOUT_S covers the non-chat tools (check_answerable takes
# about 4 minutes here, see NOTES.md); NVIDIA's default is 30 s.
(
  cd "$ROOT/vendor/auto-ontology/mcp"
  AUTO_ONTOLOGY_API_URL=http://localhost:3000 \
  AUTO_ONTOLOGY_MCP_HOST=127.0.0.1 \
  AUTO_ONTOLOGY_MCP_PORT=3003 \
  AUTO_ONTOLOGY_MCP_PUBLIC_URL=http://localhost:3003 \
  AUTO_ONTOLOGY_MCP_TIMEOUT_S=600 \
  exec uv run --frozen auto-ontology-mcp
) >"$LOG" 2>&1 &
MCP_PID=$!
trap 'kill $MCP_PID 2>/dev/null || true' EXIT

ready=""
for _ in $(seq 1 120); do
  if curl -s -o /dev/null "http://127.0.0.1:3003/.well-known/oauth-protected-resource/mcp"; then
    ready=1
    break
  fi
  if ! kill -0 $MCP_PID 2>/dev/null; then
    echo "MCP server exited; see $LOG" >&2
    exit 1
  fi
  sleep 1
done
if [ -z "$ready" ]; then
  echo "MCP server not ready after 120 s; see $LOG" >&2
  exit 1
fi

"$@"
