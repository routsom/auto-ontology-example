# Security

## Reporting a vulnerability

Please report security issues privately through GitHub's
[private vulnerability reporting](https://github.com/routsom/auto-ontology-example/security/advisories/new),
not in a public issue. You should get a reply within a week.

Vulnerabilities in NVIDIA Auto Ontology itself belong to
[NVIDIA's repository](https://github.com/NVIDIA/auto-ontology), not here.

## How this repo is meant to run

- Everything runs locally. `compose.local.yml` binds every Auto Ontology port,
  and the MCP server, to `127.0.0.1`. Auto Ontology's ingestion ports have no
  authentication of their own, so do not expose them.
- Secrets (the model API key, local passwords) live in `.env`, which is
  git-ignored and created with mode 600 by `scripts/init_env.sh`.
- The model endpoint receives the synthetic schema and values. KumoRFM, which
  uploads tables to a third party, is left off.
- Agent SQL is executed against a read-only DuckDB connection.
