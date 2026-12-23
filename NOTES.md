# NOTES

Working notes for the auto-ontology-example. Decisions, deviations from
`CLAUDE.md`, and every change to the questions or the ontology go here.

## Pinned version

| What | Value |
| --- | --- |
| Repo | <https://github.com/NVIDIA/auto-ontology> (Apache 2.0) |
| Tag | `v1.3.0` (lightweight tag) |
| Commit | `25318762ed36b717b4d87a6826e09ea42fccef3f` |
| Release published | 2026-11-24T14:56:31Z ("Auto Ontology 1.3.0") |
| Commit date | 2026-11-23 07:46:03 -0600 |
| MCP server | `mcp/` subdirectory of the same commit |
| DuckDB in the NVIDIA image | 1.5.5 (from `uv.lock`) |

`scripts/fetch_nvidia.sh` will clone that tag into `vendor/` and fail if the
checked-out commit is not the one above.

## Docs read (at the pinned commit)

`README.md`, `DEPLOYMENT.md`, `.env.example`, `docs/mcp.md`,
`docs/connections.md`, `docker-compose.yml`,
`skills/nvidia-ontology-setup/SKILL.md`, the query skill's flow, and the parts
of the source that decide model, connector and MCP-auth behaviour
(`auto_ontology/utils/llm_invoke.py`, `auto_ontology/utils/rerank.py`,
`auto_ontology/connectors/duckdb.py`, `mcp/auto_ontology_mcp/server.py`).

## Install route

**Docker Compose from the pinned checkout**, plus the MCP server run from the
same checkout on the host.

- Helm is the "official" install per the setup skill, but it needs a
  Kubernetes cluster, which adds nothing to a one-machine example. Compose
  runs the same stack (the setup skill says so).
- Compose builds the backend and frontend images from `vendor/auto-ontology`
  at the pinned tag, so the images match the commit above.
- The MCP server is **not** part of `docker-compose.yml`. It runs on the host
  with `uv run` from `vendor/auto-ontology/mcp`, not `uvx --from git+...`,
  so it is pinned to the same commit.
- The NVIDIA compose file is used as-is. Our own `compose.local.yml` is layered
  on top with `-f` and only:
  1. rebinds every published port to `127.0.0.1` (see "Differences" below),
  2. disables `pgadmin` (not needed, and its image is `latest`, unpinned),
  3. mounts `data/` read-only into the backend and ingestion containers at
     `/data`, so `CONNECTION_STRINGS=duckdb:///data/northwind.duckdb`.
- The DuckDB connector opens files with `read_only=True` by default, so the
  container and our eval checker can hold the file at the same time.
- `data/generate.py` will pin `duckdb==1.5.5` so the file format matches what
  the container reads.
- Host: macOS 13, Intel i7, 16 GB RAM, Docker through Colima (currently not
  running). Colima's default VM (2 CPU, 2 GB) is too small to build and run
  the stack; plan for `colima start --cpu 4 --memory 8`.
- Our Python tooling: `uv`, Python 3.12 (the NVIDIA backend needs `>=3.12,<3.14`;
  the host default is 3.14).

## Model endpoint

Auto Ontology has four model roles (`REASONING`, `NON_REASONING`, `EMBED`,
`RERANK`), each a triplet `<ROLE>_ENDPOINT` / `_API_KEY` / `_MODEL`, falling
back to `DEFAULT_MODELS_*`. Any OpenAI-compatible endpoint can be configured.
What the code actually does with that:

- A model name starting `openai/`, `azure/` or `aws/` goes through LangChain
  `ChatOpenAI` **with the temperature deliberately not sent** (provider default
  applies). Every other name goes through `ChatNVIDIA` at `temperature=0.0`.
- `EMBED` must be the same model for ingest and query.
- `RERANK` speaks NVIDIA NIM's `/reranking` schema or a `/rerank` schema. It is
  used only during compilation to pick the owner of bridge-table SQL
  attributes, and falls back to "first term" if it fails.
- Structured output is required.

**Plan: NVIDIA's hosted endpoint (build.nvidia.com) for all four roles, and the
same model for both eval arms.**

- Model under test: `nvidia/nemotron-3.5-lightning-30b-a3b` (the default
  `REASONING` model), at `temperature=0`.
- Schema-only arm: that model, called directly.
- Ontology arm: that model as the outer agent with MCP tools, and the same model
  inside Auto Ontology as `REASONING` / `NON_REASONING`. This keeps "same model"
  true end to end. Mixing models (for example Claude outside, Nemotron inside)
  would make it impossible to say whether the ontology or the model made the
  difference.
- Embedding: `nvidia/nemotron-3.5-embed-1b`. Rerank: `nvidia/nemotron-3.5-rerank-8b`.

Alternatives considered:

- **Local (Ollama).** Ollama is installed, but a 30B reasoning model on a 16 GB
  Intel CPU with no GPU, driving many sequential calls per question, is not
  practical. Embeddings alone could run locally, but that would not avoid the
  hosted call for the reasoning model, so it buys nothing.
- **Another OpenAI-compatible provider** via the `openai/` prefix. Works, but
  Auto Ontology then cannot fix the temperature, while the baseline arm can.
  That breaks "same settings" between arms. Usable only if we accept and
  document that difference.

**Needs your approval (ground rule 8):** this route sends the synthetic schema,
profiled column values and sample rows to NVIDIA's hosted API. The data is
synthetic, but it is still a hosted service. It also needs an `nvapi-` key in
`.env`, which you add yourself; I will not ask for it in chat.

KumoRFM stays off: `KUMO_RFM_API_URL` and `KUMO_RFM_API_KEY` are left unset,
which disables the predictive branch at startup.

## How the eval reaches the ontology (MCP)

- The MCP server exposes `check_readiness`, `search_terms`, `get_term`,
  `get_term_columns`, `get_term_sql_attributes`, `get_sql_attribute`,
  `describe_table`, `check_answerable` and `ask_question`. All read-only.
- **Auth is OAuth only.** The server takes a bearer token that Auto Ontology
  issued after a user signed in, and strips any `x-api-key`. The docs say
  "there is no way to configure a token for the server itself."
- A scripted eval therefore has to complete that OAuth flow itself. Plan for
  Phase 3: a small `eval/mcp_auth.py` that signs in as the local admin from
  `.env`, registers a client dynamically, runs the authorization-code + PKCE
  flow against `localhost:3000`, and hands the bearer token to the MCP client.
  Everything stays on localhost. If that flow turns out to need a real browser
  session, the fallback is a one-time manual sign-in whose token the harness
  reuses, which I would document.
- The ontology-arm agent sees only the question and the MCP tools. It ends by
  returning the same structured result as the baseline: either SQL or a
  refusal. The SQL it returns (usually the one `ask_question` ran) is what the
  checker executes.

## Eval design decisions (to confirm in Phase 1 and 2)

- **Explicit periods in questions.** Questions name the period ("June 2026",
  "Q3 2026") instead of "last June". `ask_question` takes no reference date, so
  relative dates would make the gold answer depend on when the run happened.
  The example question shapes in `CLAUDE.md` stay the same otherwise.
- **Same output contract for both arms:** `{"outcome": "sql" | "refuse",
  "sql": ..., "reason": ...}`.
- **Scoring:** execute the agent SQL and the gold SQL on the same DuckDB file,
  compare result sets order-insensitively, with the numeric tolerance stated in
  code. Group D: pass means `refuse`; a returned number is recorded as
  "invented". Reported separately.
- **Schema dump for the baseline:** `CREATE TABLE` statements plus 3 sample
  rows per table (common text-to-SQL practice). The ontology arm gets values
  through Auto Ontology's own profiling. This is an asymmetry in value hints
  and will be stated in the report. No exemplars in either arm.
- **Repeats.** Hosted inference at temperature 0 is not guaranteed to be
  deterministic. Plan: one run per arm for 40 questions, and if cost and rate
  limits allow, 3 runs per arm with the spread reported.
- **Snapshot the ontology.** Compilation is model-driven and differs between
  runs. After certification, export it as Ossie YAML into `results/` so the
  exact ontology the arm used is on record.

## Differences between CLAUDE.md and the NVIDIA repo

1. **More ports than ingestion are unauthenticated.** `CLAUDE.md` mentions the
   ingestion ports. The README also says the FastAPI backend on `3001` trusts
   an `x-auto-ontology-user-id` header from whoever calls it. The NVIDIA
   compose file publishes `3000`, `3001`, `3002`, `5050` (pgAdmin) and Postgres
   on all interfaces (`"3001:3001"` form). `compose.local.yml` rebinds all of
   them to `127.0.0.1` and drops pgAdmin.
2. **The MCP server binds `0.0.0.0:3003` by default** and is not in Compose.
   We set `AUTO_ONTOLOGY_MCP_HOST=127.0.0.1`, and
   `AUTO_ONTOLOGY_MCP_PUBLIC_URL` to the exact URL the client uses (the docs
   warn that `127.0.0.1` vs `localhost` breaks token binding).
3. **MCP needs an OAuth sign-in** (above). `CLAUDE.md` implies a plain
   connection.
4. **DuckDB is connection-string only** (no UI connection), and the file must
   be visible inside the containers, hence the read-only mount.
5. **The setup skill calls Helm the official install.** We use Compose, which
   the same skill lists as the one-machine route.
6. **`ask_question` ends with "can't be answered" only when the inner agent
   hits its tool-call limit** (`TEXT_TO_SQL_REACT_MAX_TOOL_CALLS`). For group D
   we should expect the refusal to come mostly from `check_answerable` plus the
   outer agent, not from `ask_question` itself.

## What could go wrong

- **Scripted OAuth for MCP fails** (Better Auth checks browser-session state on
  every call). Fallback above.
- **Rate limits on build.nvidia.com.** 40 questions, each `ask_question` is
  "tens of seconds" of sequential calls, plus compilation. `LLM_MAX_INFLIGHT`
  defaults to 6; 503s are the symptom. Run serially, with retries logged.
- **Outer-agent tool calling with Nemotron** may be weak or malformed. That is a
  legitimate result for the arm, but a harness bug would look the same, so raw
  transcripts go to `results/`.
- **Compilation drafts wrong terms**, or splits Finance and Sales meanings
  badly. That is what certification is for; logged in
  `results/certification_log.md`. Not tuned to the questions.
- **Two definitions per term are a real conflict.** The ontology has to hold
  one certified definition per term (from `DEFINITIONS.md`), with the other
  team's meaning either a separate term or rejected. How Auto Ontology
  represents that is not known until we see the drafts.
- **DuckDB file version mismatch** between our generator and the container.
  Mitigated by pinning 1.5.5.
- **Colima resources** too small to build the images; image build time on an
  Intel Mac.
- **Non-determinism** in both compilation and answering; reported as such.
- **Conflict of interest**: I write the definitions, the questions, the gold
  SQL and certify the ontology. Stated in Limits; the question set and
  `DEFINITIONS.md` are frozen and committed before any arm is run.

## Change log

- 2026-12-12: Phase 0 plan written.
- 2026-12-18: Phase 1. Changes made while writing the question set, before
  any arm ran (no results existed, so nothing was tuned to a score):
  - B09 was "Which segment had the most revenue in Q2 2026?". Both readings
    named the same segment, so it was not definition-sensitive. Replaced by
    "Which month of 2026 had the highest revenue, and how much was it?".
  - Review found A10 ("average term of signed orders") ambiguous, because
    cancelled orders carried a `signed_at`. Generator changed: a cancelled
    order never signed, so `signed_at` is null. This shifted all generated
    data; A06's account name was updated to one that exists.
  - `DEFINITIONS.md` gained "New customers in a period" (B06 relied on it).
  - Gold answers were re-verified by an independent Python recomputation from
    raw rows (16 of the 30 A-C queries, all of group B), not only by the tests.
  - Python floor widened to 3.11 to match the style rule; development uses 3.12.
- 2026-12-18: Phase 2 harness (before any model call).
  - Checker rule (agreed with the user): order-insensitive, same row count,
    every gold column must appear among the agent's columns (extras allowed),
    numbers within 0.01% relative, strings case-insensitive, a first-of-month
    gold date is a month answer. Tests prove no group B Sales reading passes.
  - Verdicts: `correct`, `wrong_result`, `sql_error`, `refused`, `invalid`;
    for group D, `refused` passes, `invented` / `answered_sql_error` fail.
  - Agent SQL runs read-only, with file access disabled and locked, and a 30 s
    timeout. Harness failures (missing database, gold SQL error) raise instead
    of being scored against the agent.
  - Runs refuse to start unless the database digest equals the pinned one.
  - Model resolution mirrors Auto Ontology's REASONING role; temperature 0.0,
    max_tokens 8192, no extra thinking flags (Auto Ontology passes none).
  - Baseline context: DDL (which declares the foreign keys, as Auto Ontology
    also reads them) plus the first 3 rows of each table by id. Those rows
    happen to show only `paid` invoices and `assigned` seats, so the baseline
    sees no other status values; the ontology arm learns values through
    Auto Ontology's profiling. This asymmetry goes in the report.
- 2026-12-18: Baseline run `results/baseline/20261218T011101Z` (3 repeats x 40,
  no transport retries). Failures were inspected by hand; none were harness
  errors. Observations for the report:
  - Group B: 0 of 30 attempts correct. Only 5 of 30 matched the Sales reading;
    the other 25 were plausible but wrong (invoices without refund netting,
    `issued_at` instead of `period_start`, a wrong 30-day window).
  - A05 and A07 failed on guessed values (`'voided'`, `'Germany'`), which the
    sample rows did not show. This is the value-hint asymmetry noted above.
  - C01: one malformed JSON answer (scored invalid), two SQL errors.
  - D07 counted logins as "website visitors" (invented) in all 3 repeats.
  - Checker change after this run, before the ontology arm: a month answer now
    also matches an English month name ("November", "Nov 2026"). Found because
    B09 answered "November"; B09 still fails on its amount (gross, not net).
    All 120 baseline answers were re-scored with the new checker: 0 verdicts
    changed.
- 2026-12-18: Phase 3 setup.
  - Docker: Colima at 4 CPU / 8 GB. NVIDIA's Dockerfile uses `RUN --mount`,
    so Docker needs the BuildKit `buildx` plugin (installed: v0.39.1, checksum
    checked against GitHub's published digest). Now in the README.
  - `make setup` layers `compose.local.yml` on NVIDIA's compose file: every
    port on 127.0.0.1, Postgres on host port 55432, pgAdmin off, `data/` mounted
    read-only. `scripts/init_env.sh` generates the local secrets into `.env`.
  - Scripted MCP OAuth (`eval/mcp_auth.py`) worked against the live server
    as planned: sign-in, dynamic registration, PKCE, consent, token.
  - **`check_readiness` misreports env connections.** It counts only
    UI-managed connections, and DuckDB can only be configured through
    `CONNECTION_STRINGS`, so it reports "no database connection" although
    `ask_question` runs SQL fine (verified). In a smoke test the agent believed
    it and refused. The ontology arm therefore does not offer `check_readiness`
    and its prompt says the deployment was checked and is ready. The other 8
    MCP tools are offered. Recorded in each run's `arm_config`.
  - **Structured output fails for some calls on NVIDIA's hosted endpoint.**
    `langchain-nvidia-ai-endpoints` 1.4.3 sends `guided_json`, which the
    endpoint rejects with HTTP 400 for some schemas (`FkHitSelection` during
    compilation, `QuestionExtractionLiteModel` in `check_answerable`). Auto
    Ontology retries for about 2 minutes, then falls back. Effects: likely the
    reason only 3 relationships were inferred; `check_answerable` takes about
    4 minutes. Not patched: the arm measures v1.3.0 with its default model and
    endpoint. The MCP server's non-chat timeout was raised from 30 s to 600 s
    (`AUTO_ONTOLOGY_MCP_TIMEOUT_S`) so `check_answerable` can finish.
  - Certification: see `results/certification_log.md`. The certified ontology
    was committed (`fe15c50`) before the ontology arm's first question.
  - The Ossie export in v1.3.0 does not include SQL attributes, so the native
    export is kept as well.
- 2026-12-18: Ontology run `results/ontology/20261218T195526Z` stopped after
  8 answers: the harness registered a new OAuth client per question and Auto
  Ontology's rate limiter refused the 9th registration (HTTP 429). Fixed in
  `794d17d` (one session and one client per run, a fresh token per question,
  backoff on 429) and resumed with the same run id. The 8 answers already
  recorded were kept; the fix touches sign-in only, not how a question is
  answered. `run.part1.log` is the log before the resume; `run.json` keeps the
  commit the run started at.
- 2026-12-18: The same run stopped again after 54 answers (repeat 2, B05).
  NVIDIA's hosted endpoint went down: 503 "Service is not ready" from 21:24:16
  UTC, then HTTP 400 "DEGRADED function cannot be invoked" for the model's
  function id. Auto Ontology's own model calls failed in the same window. The
  last answer recorded before it (B04) was saved at 21:23:34, so no recorded
  answer overlaps the outage. The harness was not changed: a 400 is not
  retried, which stops the run instead of scoring answers that Auto Ontology
  produced while its model was unavailable. The run was resumed with the same
  run id once the endpoint answered again. `run.part2.log` is the log of the
  second part. After the run, Auto Ontology's container log is checked for
  model failures inside any recorded answer's time window.
- 2026-12-19: Code review fixes after the run. None changes a recorded answer or
  the report (`results/REPORT.md` regenerates byte for byte):
  - The ontology arm now counts every tool call against the 12-call budget,
    including calls to unavailable tools or with malformed arguments, and caps
    a single turn at the budget. In the recorded run no call was rejected and
    no attempt went over 12 calls, so the run behaved as the fixed code would.
  - `scripts/certify.py` checks every precondition before writing, and stops if
    two drafted terms cover one table.
  - `scripts/with_mcp.sh` fails if the MCP server is not ready within 120 s.
  - `eval/report.py` handles an empty group (a partial run).
  - Documentation: the README states the ontology arm's extra prompt text, and
    the certification log records that "Active users" uses `current_date`.
- 2026-12-22: Phase 5 (optional gate) fit check. **Skipped: portcullis does not
  fit cleanly in front of Auto Ontology's MCP server.**
  - Tested `routsom/portcullis` at commit
    `65693ac26b6169c3a6f1de424933b432c619deb6` (2026-09-12; the repo has no
    release tags), built on the host, bound to `127.0.0.1:8080`, upstream
    `http://localhost:3003/mcp`, one bearer-token principal, a two-rule policy
    and the audit log on. Not committed; the probe ran against the live stack.
  - Control: direct to the MCP server with an Auto Ontology OAuth token,
    `initialize` and `tools/list` return 200.
  - Through portcullis, the gateway authenticated the agent, allowed and
    relayed `initialize`, and Auto Ontology answered **401 Unauthorized**
    (its own log shows it). Presenting the Auto Ontology token to portcullis
    instead gets portcullis's own 401: it accepts only its configured tokens.
  - Cause, in the code: `UpstreamPool::forward` (`crates/pc-edge/src/upstream.rs`)
    sends only `Content-Type` and `Accept` upstream. There is no way to attach
    or forward an upstream `Authorization` header, and Auto Ontology accepts
    only per-user OAuth tokens with no static token (see "How the eval reaches
    the ontology"). It also does not relay `Mcp-Session-Id` in either
    direction, which a stateful Streamable HTTP server like this one needs
    after `initialize`. Either gap alone blocks the setup.
  - What did work: a policy rule denied `tools/call describe_table` with 403
    before any upstream call, and both the allowed and the denied decision were
    written to the hash-chained audit log. So the policy gate itself behaves as
    documented; it just cannot reach this upstream.
  - Making it fit would mean changing portcullis (upstream credential injection
    from its broker, session-id relay) or putting an unauthenticated proxy
    between the two, which would undo ground rule 6. Neither belongs in this
    repo, so the phase is skipped as `CLAUDE.md` allows. No eval result changes.
- 2026-12-23: Phase 5 done after all. The two gaps were fixed in portcullis
  itself, not here (routsom/portcullis PR #1, merged as
  `052e8b85f34a51cf987cf69b75287cdb5bd54671`):
  - A broker process now sits in the upstream path for upstreams that need a
    credential. It holds an OAuth refresh token, exchanges it for access
    tokens, and stores each rotated refresh token. Auto Ontology rotates on
    every refresh (checked live), so the stored copy must be kept current.
  - The upstream's `Mcp-Session-Id` is carried inside the gate's signed
    session token.
  - A refused tool call now gets a JSON-RPC error instead of HTTP 403. Live,
    the 403 made the MCP Python SDK end the whole session, so the agent could
    not see or act on the refusal.
  - This repo: `scripts/fetch_portcullis.sh` (pinned build),
    `scripts/with_gate.sh` (per-run keys in a private temp dir, deleted on
    exit), `gate/` (allowlist policy, credential step, demo),
    `McpAuth.refresh_credential()` (a client registered for the refresh grant),
    and `MCP_GATE_URL` support in `eval/run_eval.py`. Gated runs go to
    `results/ontology-gated/` so the report keeps using the recorded runs.
  - The policy allowlists the protocol methods and the eight tools the eval
    offers. Allowlisting rather than denying `check_readiness` alone means a
    tool added by a later server version is refused until someone reviews it.
  - `make gate-demo`: `search_terms` was answered, `check_readiness` was
    refused with `-32001`, and `tools/list` on the same session still worked.
    The audit log recorded each decision.
  - `GATE=1 make eval-ontology ARGS="--only B01,D01 --run-id gate-smoke"`:
    B01 correct (785 s), D01 refused (68 s), n=1 each. The gate allowed all
    15 tool calls (search_terms 7, ask_question 4, get_term_columns 2,
    get_term_sql_attributes 1, check_answerable 1) and both handshakes. One
    gated sample says nothing about accuracy. In the recorded runs B01 is
    correct in 1 of 3 repeats. The point is that the agent works unchanged
    behind the gate.
  - Not used: portcullis's Linux sandbox, its tool-poisoning scanner, and
    rate limits. The eval's own 12-call budget still applies.
