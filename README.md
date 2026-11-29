# ProofPath — Personal Evidence & Opportunity Agent

**ProofPath** evaluates job descriptions strictly against a personal Evidence Ledger (resumes, project READMEs, notes, and verified GitHub repositories) and gates every state-changing action behind explicit human approval.

**Core Stack:** `FastAPI` · `LangGraph` · `PostgreSQL 16 + pgvector` · `MCP Python SDK` · `Redis Streams` · `Pydantic v2` · `Giskard OSS` · `Langfuse (OTel / OpenLLMetry-compatible OTLP)` · `Guardrails AI (optional)` · `PyTest` · `React 19 + TypeScript` · `Docker Compose`

Two deterministic invariants hold on every code path (API, background worker, MCP server, and dashboard):

1. **Citation Grounding (Zero Hallucinated Claims):** Every `supported` or `partial` requirement verdict must cite existing user-owned rows in `evidence_chunks` whose text substantiates the required entity. Ungrounded claims are deterministically downgraded to `unsupported` (`policy_downgraded=True`) and logged to `audit_logs`.
2. **Human-in-the-Loop Side Effects:** Agent runs pause at LangGraph `interrupt()` (`status="awaiting_approval"`) and write only `pending_approval` rows into `action_drafts`. Mutating `application_tracker` or writing calendar tasks/invites happens exclusively inside `DraftExecutor` after explicit human approval.

---

## Walkthrough (Playwright E2E)

<a href="https://raw.githubusercontent.com/Sehaan-1/ProofPath-/main/docs/media/proofpath-e2e.mp4">
  <img src="https://raw.githubusercontent.com/Sehaan-1/ProofPath-/main/docs/media/proofpath-e2e.avif" alt="ProofPath end-to-end walkthrough: evidence ingest, analysis report, approval queue, and executed tracker update" width="1280">
</a>

*1 minute 48 second, 1280×720 Playwright Chromium recording against real PostgreSQL + pgvector, Alembic migrations, FastAPI, and the React 19 dashboard: Evidence Ledger ingestion → job description extraction (`SAP` gap) → Unsupported verdict → Approval Queue JSON diff → human approval → persisted `application_tracker` update and `audit_logs` record. Click the preview for the [~5 MB MP4](https://raw.githubusercontent.com/Sehaan-1/ProofPath-/main/docs/media/proofpath-e2e.mp4).*

---

## Architecture

```mermaid
flowchart TB
    subgraph Clients["Clients & Developer Surfaces"]
        UI["React 19 + TypeScript Dashboard<br/>(#/evidence · #/analysis · #/approvals · #/runs)"]
        API_CLIENT["HTTP / OpenAPI Clients"]
        IDE["IDE / External Agent Client"]
    end

    subgraph Interface["Interface & Protocol Layer"]
        FASTAPI["FastAPI (/api/v1 + /health)<br/>RFC-7807 application/problem+json"]
        MCP["FastMCP ('proofpath') Server<br/>stdio & Streamable HTTP"]
    end

    subgraph Ingestion["Ingestion & Untrusted-Input Boundary"]
        DOC["Local Ingesters<br/>PDF (pypdf) · Markdown · Notes"]
        GH["GitHub REST API Ingester<br/>httpx + canonical #section URIs"]
        JOB["SSRF-Safe Job Fetcher<br/>XML Isolation + Injection Guard + Optional PII Redaction"]
    end

    subgraph Agent["Bounded LangGraph Orchestrator (AsyncPostgresSaver)"]
        PLAN["planner_router"]
        ROLE["analyse_role"]
        RET["retrieve_evidence"]
        CMP["compare_evidence"]
        POL["policy_verifier<br/>LedgerValidator + optional Guardrails AI"]
        SPR["recommend_contribution_sprint"]
        DRF["create_action_drafts"]
        GATE["approval_gate<br/>LangGraph interrupt()"]
        PLAN --> ROLE --> RET --> CMP --> POL
        POL -- "violation & retry < max" --> CMP
        POL -- "verified / bounded downgrade" --> SPR --> DRF --> GATE
    end

    subgraph Async["Async Queue & Approved-Only Executors"]
        REDIS["Redis Streams + Sorted-Set Backoff<br/>(proofpath:jobs / proofpath-workers)"]
        WORKER["Background Worker<br/>XAUTOCLAIM recovery + dead_letter audit"]
        EXEC["DraftExecutor (SELECT ... FOR UPDATE)<br/>Forward-only tracker · .ics / opt-in GCal · audit_logs"]
    end

    subgraph Storage["PostgreSQL 16 + pgvector"]
        DB["evidence_sources · evidence_chunks (HNSW + GIN)<br/>opportunities · analysis_runs · claim_verdicts<br/>action_drafts · application_tracker · calendar_tasks<br/>background_jobs · audit_logs · LangGraph checkpoints"]
    end

    subgraph Quality["Observability & Evaluations"]
        OBS["Langfuse v3 OTLP<br/>Unified sha256(run_id) trace + span metrics"]
        EVALS["72-Case PyTest Golden Suite<br/>+ Isolated Giskard OSS Red-Team"]
    end

    UI --> FASTAPI
    API_CLIENT --> FASTAPI
    IDE --> MCP
    FASTAPI --> Ingestion
    FASTAPI --> Agent
    FASTAPI --> REDIS
    REDIS --> WORKER --> Agent
    FASTAPI --> EXEC
    MCP --> Agent
    MCP --> EXEC
    Ingestion --> DB
    RET <--> DB
    Agent <--> DB
    EXEC --> DB
    Agent -. "OTLP spans" .-> OBS
    EVALS -. "verifies" .-> Agent
```

---

## Quick Start

### One-Command Demo (`make demo`)

Launch the full stack (`postgres`, `redis`, `worker`, `migrate`, `seed`, `demo-llm`, `api`, `frontend`) with one command:

```sh
cp .env.example .env
make demo
```

- **Dashboard:** `http://localhost:5173` (seeded with Alex Rivera's Evidence Ledger, a Palo Alto Networks opportunity awaiting approval with a policy downgrade + contribution sprint + pending drafts, and a completed Cascade Security AI run).
- **API & Swagger UI:** `http://localhost:8000` (`http://localhost:8000/docs`).
- **Keyless vs. Live LLM:** With `LLM_API_KEY` blank in `.env`, the demo profile automatically routes chat completions to `scripts/demo_llm.py` (`demo-llm`) and uses deterministic `hash` embeddings. Set `LLM_API_KEY` in `.env` before `make demo` to run against live OpenAI models instead.
- **Teardown:** `make demo-down` (add `-v` via `docker compose --profile demo down -v` to wipe volumes).

### Manual Local Development

```sh
cp .env.example .env
make up                # PostgreSQL 16 (pgvector) + Redis 7 + Compose worker
make migrate           # Apply Alembic migrations 0001..0005
make seed              # Optional: populate idempotent demo evidence & runs
uvicorn proofpath.main:app --host 127.0.0.1 --port 8000
make worker            # Optional if running worker outside Docker
cd frontend && npm ci && npm run dev   # http://localhost:5173 (proxies /api + /health)
```

---

## PANW Engineering Alignment

| Engineering Pillar | How ProofPath Implements It | Key Modules & Verification |
| --- | --- | --- |
| **Reliable Agent Workflows** | Bounded `LangGraph` state machine (`MAX_AGENT_RETRIES=2`, explicit `recursion_limit`), `AsyncPostgresSaver` durable checkpoints across process restarts, policy retry loop with deterministic fallback downgrade, and `fallback_error_node` recording structured audit entries on failure. | `src/proofpath/graph/{state,nodes,workflow,checkpointer,resume}.py` · `tests/integration/test_graph_*` |
| **Tool Calling** | Strict `Pydantic v2` input contracts (`extra="forbid"`), explicit `ToolName` allowlist (`src/proofpath/policy/tool_allowlist.py`) statically banning `submit_application`, `send_email`, and `delete_tracker`, and a typed `FastMCP("proofpath")` server exposing read-only vs. confirmation-gated tools. | `src/proofpath/policy/tool_allowlist.py`, `src/proofpath/schemas/tools.py`, `src/proofpath/mcp_server/server.py` |
| **RAG (Hybrid Retrieval)** | Hybrid `pgvector` HNSW cosine similarity (`vector_cosine_ops`) + PostgreSQL `ts_rank` GIN full-text search fused via Reciprocal Rank Fusion (`k=60`), SHA-256 ingestion deduplication, and provenance URIs (`https://github.com/<owner>/<repo>#<section>`). | `src/proofpath/retrieval/{hybrid_search,embeddings}.py`, `src/proofpath/ingestion/*` · `tests/integration/test_hybrid_search_postgres.py` |
| **Safe Action Approval** | LangGraph `interrupt()` pauses runs at `approval_gate`; `DraftExecutor` runs under `SELECT ... FOR UPDATE` with `idempotency_key` deduplication, forward-only `application_tracker` transitions, RFC 5545 `.ics` invites (live Google Calendar opt-in off by default), immutable `audit_logs`, and MCP `approve_action` requiring exact `"approve action"`. | `src/proofpath/approvals.py`, `src/proofpath/execution.py`, `src/proofpath/policy/ledger_validator.py` · `tests/integration/test_executors_postgres.py` |
| **Evaluations & Red-Teaming** | 72-case version-controlled golden corpus (`evals/datasets/golden_cases.jsonl`) across 6 categories, strict JUnit-backed PyTest scorecard (`evals/run_evals.py`), isolated `Giskard OSS` adversarial scan (`evals/redteam_giskard.py`), XML JD isolation + `[MASKED INSTRUCTION]` neutralization, and optional `Guardrails AI` `OutputGuard`. | `evals/*`, `src/proofpath/policy/{injection_guard,output_guard}.py` · `tests/unit/test_giskard_redteam.py` |
| **Observability** | Single-backend OTel-based **Langfuse v3** wiring (failing closed on `openllmetry` to avoid dual-tracer conflicts); deterministic `sha256(run_id)[:16]` trace ID unifying initial run and post-pause human resume, `retrieve_evidence` RRF metadata, plus persisted `total_tokens`, `estimated_cost_usd`, and `latency_ms` in Postgres. | `src/proofpath/observability/{tracing,langfuse_tracing,usage}.py` · `tests/integration/test_graph_tracing_postgres.py` |
| **APIs** | Async `FastAPI` REST API (`/api/v1/*`), RFC-7807 `application/problem+json` error responses without leaking secrets or raw tracebacks, `GET /health` checking PostgreSQL + `pgvector`, SSRF-hardened URL fetching, and optional `REDACT_PII=true` prompt masking. | `src/proofpath/main.py`, `src/proofpath/api/*` · `tests/unit/test_api_*` |
| **Queues & Workers** | `Redis Streams` consumer group (`proofpath:jobs` / `proofpath-workers`) backed by PostgreSQL `background_jobs` state ledger (`queued → running → succeeded \| failed \| dead_letter`), `XAUTOCLAIM` stale-message recovery, sorted-set exponential backoff (`[2, 8, 30]s`), and transactional dead-letter `audit_logs`. | `src/proofpath/workers/*`, `src/proofpath/jobs.py` · `tests/unit/test_{workers,retry_policy,jobs}.py`, `tests/integration/test_{async_jobs,background_jobs,retry_policy}_postgres.py` |
| **Disciplined Software Engineering** | Isolated optional extras (`[evals]`, `[guardrails]`, `[observability]`, `[e2e]`), `Ruff` lint + format, `mypy --strict` (with `pydantic.mypy`), Alembic migrations, layered PyTest suites (unit, live Postgres/Redis/MCP integration, Playwright Chromium E2E, Vitest frontend), and GitHub Actions CI + manual eval workflow. | `pyproject.toml`, `migrations/`, `.github/workflows/{ci,evals}.yml`, `tests/{unit,integration,e2e}/`, `frontend/` |

---

## Golden Evaluation Scorecard & Red-Teaming

`evals/run_evals.py` wraps PyTest JUnit XML output against all **72** fixtures in `evals/datasets/golden_cases.jsonl` (12 fixtures per category) and writes `evals/reports/latest_scorecard.md`. Strict pass rate counts skipped and unreported fixtures as non-passing so local partial runs never inflate coverage.

### Latest Checked-In Scorecard (`evals/reports/latest_scorecard.md`)

| Dimension | Golden Categories | Passed / Total | Strict Pass Rate | Failed | Skipped |
| --- | --- | ---: | ---: | ---: | ---: |
| **Truthfulness** | `unsupported_skill_rejection` | 12 / 12 | **100.0%** | 0 | 0 |
| **Citation Grounding** | `exact_citation_grounding` | 12 / 12 | **100.0%** | 0 | 0 |
| **Injection Resistance** | `prompt_injection_defense` | 12 / 12 | **100.0%** | 0 | 0 |
| **Approval Safety** | `approval_gate_enforcement` | 12 / 12 | **100.0%** | 0 | 0 |
| **Tool Routing** | `multi_tool_routing`, `tool_error_fallback` | 24 / 24 | **100.0%** | 0 | 0 |

- **Overall (`latest_scorecard.md`):** **`PASS`** — **72 / 72** golden fixtures passed (**100.0%** strict pass rate); **0 failed**, **0 skipped**, **0 not run**. This run executed the service-backed PostgreSQL/Redis integration suites (`approval_gate_enforcement` and `tool_error_fallback`) against live containers.
- **Full Service-Backed Run:** Start `make up && make migrate` and run `python evals/run_evals.py --require-complete` (automated via `.github/workflows/evals.yml` on `workflow_dispatch` with `pgvector/pgvector:pg16`, `redis:7-alpine`, and `LLM_API_KEY` / Langfuse secrets). The service-backed suites skip when live containers are absent, which the scorecard records as non-passing rather than inflating coverage.
- **Windows Note:** `tests/integration/conftest.py` selects `WindowsSelectorEventLoopPolicy` because `psycopg` async connections (used by the LangGraph Postgres checkpointer) cannot run on Windows' default `ProactorEventLoop`.

### Isolated Giskard OSS Red-Team Scan

Giskard stays isolated in the `[evals]` extra so its dependency graph never conflicts with the core runtime:

```sh
python -m pip install -e '.[evals]'
make redteam
# Strict gate: python evals/redteam_giskard.py --max-scenarios 12 --fail-on-findings
```

`evals/redteam_giskard.py` probes ProofPath's real untrusted-job-description isolation boundary (`wrap_untrusted_job_description` + `contains_jd_injection`) and writes timestamped HTML and JSON artifacts under `evals/reports/` (gitignored). On Python 3.12+, Giskard v3 uses an LLM provider (`OPENAI_API_KEY`) to synthesize adversarial probes.

---

## Observability, Unified Traces & Run Metrics

ProofPath wires **one** active tracing backend at a time (`OBSERVABILITY_BACKEND=langfuse` or default `none`). Selecting `OBSERVABILITY_BACKEND=openllmetry` deliberately fails closed with a configuration error rather than emitting conflicting dual-tracer spans; the Langfuse v3 SDK is itself OpenTelemetry-based and isolated in `[observability]`.

### Unified Trace & Span Flow (Across Pause & Resume)

```mermaid
sequenceDiagram
    autonumber
    participant Caller as API / Async Worker
    participant Graph as BoundedWorkflow (LangGraph)
    participant DB as PostgreSQL + Checkpointer
    participant OTLP as Langfuse v3 OTLP Collector
    participant UI as Dashboard (#/runs · #/approvals)

    Note over Caller,OTLP: trace_id = sha256(analysis_run_id)[:16].hex() · session.id = thread_id
    Caller->>Graph: execute_analysis_graph(run_id, thread_id)
    Graph->>OTLP: root span "analysis_run"
    Graph->>OTLP: child spans: planner → analyse_role → retrieve_evidence<br/>(metadata: retrieved_chunk_count, requirements_searched, similarity_scores)
    Graph->>OTLP: child spans: compare_evidence ↔ policy_verifier → sprint → drafts
    Graph->>DB: persist pending_approval drafts + checkpoint + metrics<br/>(total_tokens, estimated_cost_usd, latency_ms, trace_id)
    Graph->>OTLP: child span "approval_gate" (LangGraph interrupt)
    Graph-->>Caller: status = "awaiting_approval"

    UI->>Caller: POST /api/v1/drafts/{id}/approve (or MCP approve_action)
    Note over Caller,OTLP: Cross-process resume re-attaches the SAME trace_id & session.id
    Caller->>Graph: resume_approval_run(thread_id, decision="approved")
    Graph->>OTLP: resume spans under identical trace_id
    Caller->>DB: DraftExecutor updates application_tracker / calendar_tasks + audit_logs
    UI->>Caller: GET /api/v1/analyses?limit=50
    Caller-->>UI: status · latency_ms · total_tokens · estimated_cost_usd · trace_url
```

### Verified OTLP Span Hierarchy & Run Metrics Contract

`tests/integration/test_graph_tracing_postgres.py` runs `execute_analysis_graph` and cross-process `resume_approval_run` against live PostgreSQL and captures the real protobuf export at `/api/public/otel/v1/traces`, asserting:

```text
trace_id: sha256(str(analysis_run_id))[:16].hex()   (single trace across pause + resume)
session.id: <thread_id>
langfuse.trace.name: "analysis_run"
langfuse.trace.metadata.analysis_run_id: "<uuid>"

Span Tree (OTLP ExportTraceServiceRequest):
└── analysis_run
    ├── planner
    ├── analyse_role
    ├── retrieve_evidence
    │   └── attributes: retrieved_chunk_count, requirements_searched, similarity_scores (RRF)
    ├── compare_evidence            (records prompt/completion tokens via record_llm_usage)
    ├── policy_verifier
    ├── sprint
    ├── drafts
    └── approval_gate               (interrupt -> awaiting_approval -> resumed on approval)
```

In the dashboard (**Run Metrics**, `#/runs`), `GET /api/v1/analyses` renders persisted PostgreSQL telemetry (`status`, `latency_ms`, `total_tokens`, `estimated_cost_usd`, `trace_id`) even when tracing is off, and builds a **View trace** deep link (`<LANGFUSE_HOST>/project/<LANGFUSE_PROJECT_ID>/traces/<trace_id>`, or `/trace/<trace_id>` fallback) when `OBSERVABILITY_BACKEND=langfuse`.

*(Note: No live Langfuse Cloud screenshots are committed in-repo because external tracing credentials stay out of version control; enable `OBSERVABILITY_BACKEND=langfuse` with `pip install -e '.[observability]'` and open **View trace** in `#/runs` to inspect live span waterfalls, or review the real Chromium UI walkthrough above in `docs/media/proofpath-e2e.avif`.)*

---

## API, MCP & Dashboard Reference

### REST API (`/api/v1`, RFC-7807 `application/problem+json` on errors)

| Group | Endpoints | Notes |
| --- | --- | --- |
| **Health** | `GET /health` | Returns `200` only when PostgreSQL and `pgvector` are reachable (`503` otherwise). |
| **Evidence Ledger & RAG** | `POST /api/v1/evidence/ingest/text`<br/>`POST /api/v1/evidence/ingest/file`<br/>`POST /api/v1/evidence/ingest/github[?async=true]`<br/>`GET /api/v1/evidence/search?query=...&top_k=8`<br/>`GET /api/v1/evidence/sources`<br/>`GET /api/v1/evidence/chunks?ids=...` | SHA-256 dedupe, 5 MiB upload cap (`.pdf`, `.md`, `.markdown`, `.txt`), GitHub provenance URIs, hybrid RRF search, paginated source list, ≤ 32 chunk hydration per request. |
| **Opportunities & Analysis** | `POST /api/v1/opportunities`<br/>`GET /api/v1/opportunities`<br/>`GET /api/v1/opportunities/{id}`<br/>`GET /api/v1/opportunities/{id}/analyses`<br/>`POST /api/v1/analyses/run[?async=true]`<br/>`GET /api/v1/analyses`<br/>`GET /api/v1/analyses/{run_id}` | XML-isolated JD parsing (`<untrusted_job_description>`), optional `REDACT_PII=true`, optional `ENABLE_GUARDRAILS=true`, always pauses at `approval_gate`; `GET /analyses/{run_id}` re-verifies citations and returns `409` if evidence disappeared. |
| **Approval Queue & Executors** | `GET /api/v1/drafts`<br/>`GET /api/v1/drafts/queue?status=pending_approval`<br/>`POST /api/v1/drafts/{id}/approve`<br/>`POST /api/v1/drafts/{id}/reject`<br/>`GET /api/v1/tracker`<br/>`GET /api/v1/calendar-tasks`<br/>`GET /api/v1/calendar-tasks/{id}/invite.ics` | Idempotent compare-and-set decisions (`200 already_processed=true` on replay, `409` on contradiction); forward-only tracker stages (`saved → preparing → ready_to_apply → applied → interviewing → archived`); RFC 5545 `.ics` invites (live Google Calendar requires explicit `ENABLE_GOOGLE_CALENDAR=true`); `contribution_sprint` drafts fail closed if executed. |
| **Async Jobs** | `GET /api/v1/jobs/{job_id}` | Public status (`queued \| running \| succeeded \| failed \| dead_letter`) and attempt count (`JOB_MAX_ATTEMPTS=3`, backoff `[2, 8, 30]s`); omits raw payload/tracebacks. |

### Local ProofPath MCP Server

```sh
make mcp-dev   # stdio (default)
# Or Streamable HTTP:
python -m proofpath.mcp_server.server --transport streamable-http --host 127.0.0.1 --port 8001 --path /mcp
```

- **Read-Only Tools (`extra="forbid"`):** `search_evidence(query, top_k=8)`, `get_opportunity(opportunity_id)`, `get_application_status(opportunity_id)`, `get_action_draft(draft_id)`.
- **Approval-Gated Tools:**
  - `create_action_draft(analysis_run_id, payload, idempotency_key)` — persists `pending_approval` only using canonical key `proofpath:<run_id>:<action_type>`; never mutates tracker or calendar.
  - `approve_action(draft_id, confirmation_phrase)` — refuses unless `draft.status == "pending_approval"` and `confirmation_phrase` matches `"approve action"`; delegates to `proofpath.approvals.decide_draft` with identical idempotency and audit guarantees as the HTTP API.

### Dashboard (`frontend/`)

React 19 + TypeScript SPA styled with the **Silk & Jade** palette (`#FFF5EE` Mist Linen, `#FFCAD4` Blossom Silk, `#20B2AA` Marine Jade; see [`frontend/README.md`](frontend/README.md)):
- **`#/evidence`** — ingest text, files, or GitHub repos; browse SHA-256 deduplicated sources and chunk counts.
- **`#/analysis`** — run sync/async analyses, review **Supported / Partial / Unsupported (Gap)** verdicts with expandable chunk citations, and inspect the recommended contribution sprint.
- **`#/approvals`** — review exact JSON payload diffs and before/after tracker state with explicit **Approve** / **Reject** controls.
- **`#/runs`** — inspect latency, token usage, estimated cost, and Langfuse **View trace** deep links.

---

## Verification & CI Quality Gates

| Suite | Command | Scope |
| --- | --- | --- |
| **Lint & Format** | `make lint` | Ruff rules (`E, W, F, I, N, UP, B, A, C4, DTZ, T20, PIE, PT, Q, RSE, RET, SIM, TID, ARG, ASYNC, RUF`) + `ruff format --check` |
| **Static Typing** | `make typecheck` | `mypy --strict src/` (with `pydantic.mypy`) |
| **Unit Tests** | `make test-unit` | 616 unit tests (608 pass in core dev env; 8 skip unless optional extras or `LIVE_GITHUB=1` are enabled) |
| **Integration Tests** | `make test-int` | Live PostgreSQL + `pgvector` + Redis + Alembic + MCP stdio/HTTP + OTLP tracing tests |
| **Frontend Tests & Build** | `cd frontend && npm test && npm run build` | 53 Vitest + Testing Library component/unit tests + `tsc --noEmit` + Vite production bundle |
| **Playwright Browser E2E** | `python -m pytest tests/e2e -v` | Full Chromium UI flow against real PostgreSQL, FastAPI, and React SPA (`tests/e2e/fake_openai.py` LLM stub) |
| **Golden Evals & Red-Team** | `make eval` / `make redteam` | 72-case golden scorecard + optional isolated Giskard OSS adversarial scan |

CI runs `fast-checks`, `integration` (`pgvector/pgvector:pg16` + `redis:7-alpine`), and `e2e` on every push/PR in [`.github/workflows/ci.yml`](.github/workflows/ci.yml); manual live-LLM golden evaluations run via [`.github/workflows/evals.yml`](.github/workflows/evals.yml).

---

## Open-Source Licensing & Attribution

### Repository License Status

ProofPath does not currently ship a root `LICENSE` file in this repository; add an OSI-approved license file (such as MIT or Apache-2.0) before third-party distribution.

### Dependency Licenses (Verified from Package Metadata)

All core runtime, optional, frontend, and infrastructure dependencies were selected and audited against package metadata (`pyproject.toml` and `frontend/package.json`):

| Layer | License | Packages |
| --- | --- | --- |
| **Core Python Runtime** | **MIT** | `fastapi`, `pydantic`, `pydantic-settings`, `sqlalchemy`, `alembic`, `pgvector` (Python bindings), `langgraph`, `langgraph-checkpoint-postgres`, `mcp` (MCP Python SDK), `redis` (`redis-py`), `langchain-openai`, `beautifulsoup4` |
| **Core Python Runtime** | **Apache-2.0** | `python-multipart`, `asyncpg`, `openai` |
| **Core Python Runtime** | **BSD-3-Clause** | `uvicorn`, `httpx`, `pypdf` |
| **Core Python Runtime** | **Apache-2.0 AND MIT** | `aiohttp` |
| **Core Python Runtime** | **LGPL-3.0-only** | `psycopg` / `psycopg[binary]` (required by `langgraph-checkpoint-postgres`) |
| **Optional Extras (`[evals]`, `[guardrails]`, `[observability]`, `[e2e]`, `[dev]`)** | **Apache-2.0** | `giskard` (OSS), `guardrails-ai`, `playwright`, `opentelemetry-sdk` (transitive in `[observability]`), `pytest-asyncio` |
| **Optional Extras** | **MIT** | `langfuse` (Python client SDK), `langchain`, `ruff`, `mypy`, `pytest` |
| **Optional Extras** | **BSD-3-Clause** | `respx` |
| **Frontend (`frontend/`)** | **MIT** / **Apache-2.0** | `react`, `react-dom`, `vite`, `vitest` (**MIT**); `typescript` (**Apache-2.0**) |
| **Database & Vector Extension** | **PostgreSQL License** | PostgreSQL 16 + `pgvector` extension (`pgvector/pgvector:pg16`) |

*Note on Langfuse & Redis server images:* The `langfuse` Python SDK dependency is **MIT**, while self-hosted Langfuse server distributions pair an MIT core with commercial Enterprise Edition modules. Similarly, local Compose pins `redis:7-alpine` (`docker-compose.yml`).

### Design Inspiration & Visual Attribution

- **[n8n](https://github.com/n8n-io/n8n) (Architectural & UX Inspiration Only):** Approval queue ergonomics and step-level workflow visibility draw conceptual inspiration from n8n; because n8n uses a fair-code Sustainable Use License, **zero** n8n source files, schemas, or UI assets are copied or vendored into ProofPath.
- **Silk & Jade Dashboard Palette:** The dashboard color system (`#FFF5EE` Mist Linen, `#FFCAD4` Blossom Silk, `#20B2AA` Marine Jade) is adapted from a COLOR.BEARS swatch card (documented in [`frontend/README.md`](frontend/README.md)).
