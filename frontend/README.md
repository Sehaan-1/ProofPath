# ProofPath Dashboard (`frontend/`)

Minimal React 19 + TypeScript dashboard for ProofPath's **Evidence Ledger**
(3.1.1a), **Analysis Report** (3.1.1b), **Approval Queue** (3.1.2a), and
**Run Metrics** (3.1.2b). It is a thin, local-first client over the real FastAPI
backend — there is no mock layer; every panel reads from `/api/v1/*`
(same-origin, via the dev-server proxy in development).

The only side-effectful calls in the UI are the explicit **Approve** / **Reject**
buttons in the Approval Queue. Starting an analysis always stops at the human
approval gate; nothing is auto-approved and no draft executes on page load.

## Run it

```sh
# 1. backend (from repo root)
make up && make migrate
uvicorn proofpath.main:app --host 127.0.0.1 --port 8000

# 2. frontend (from frontend/)
npm install
npm run dev        # http://localhost:5173 — proxies /api + /health to $PROOFPATH_API_ORIGIN (default http://127.0.0.1:8000)
```

Other scripts: `npm run build` (typecheck + production bundle into `dist/`),
`npm run preview` (serve the built bundle, same host/port),
`npm run typecheck`, `npm test` (vitest + Testing Library, jsdom).

The dev/preview servers bind `0.0.0.0` and allow the `.e2b.app` preview domain
(`server.allowedHosts`). Set `PROOFPATH_API_ORIGIN` to point the proxy at a
non-default backend. If the backend is unreachable, API calls surface a
`502 application/problem+json` produced by the proxy, and each panel shows its
own retryable error/empty state.

## Views

Navigation is hash-based: `#/evidence`, `#/analysis`, `#/approvals`, `#/runs`.

### Evidence Ledger (3.1.1a)
- Ingest form: paste text, upload `.pdf` / `.md` / `.txt` (5 MiB cap), or a public
  GitHub repo (`owner/name` or URL, optional `#section`). GitHub ingest accepts
  `?async=true` (`202 + job_id`) and polls `GET /api/v1/jobs/{id}`.
- Indexed sources list: source-type filter, chunk counts, canonical URI links
  (`source_sha256` short display), copyable content hashes, refresh + pagination.

### Analysis Report (3.1.1b)
- Pick an opportunity (from `GET /api/v1/opportunities`) with requirement
  priorities (`must_have` / `nice_to_have`) shown as chips.
- Run a new analysis (`POST /api/v1/analyses/run`, sync or async) or open a prior
  run (`GET /api/v1/opportunities/{id}/analyses`, `GET /api/v1/analyses/{run_id}`).
- Verdicts grouped **Supported / Partial / Unsupported (Gap)** with requirement
  text, gap notes, policy-downgrade markers, and expandable source citations
  (native `<details>` accordions, citation bodies batch-loaded in one
  `GET /api/v1/evidence/chunks?ids=…` call — max 32 ids per request).
- Recommended contribution sprint (read-only card: scope, deliverables, estimate,
  target gap requirements, rationale) plus a pending-drafts summary that links to
  the Approval Queue. Nothing here executes side effects.

### Approval Queue (3.1.2a)
- Loads `GET /api/v1/drafts/queue?status=pending_approval`, newest run first, with
  the opportunity context and current tracker row.
- Each draft shows the **exact persisted JSON payload** as a line diff
  (current state → proposed payload, `−` removed / `+` added) plus a readable
  before/after table. The payload can be copied verbatim.
- The preview mirrors real execution semantics rather than just the payload:
  tracker stages are forward-only (`TrackerRepo.advance` never regresses), notes
  survive when the payload omits them, calendar blocks create a local task +
  `.ics`, and contribution sprints are called out as advisory (the executor
  fails closed with `unsupported_action_type`).
- **Approve** and **Reject** call `POST /api/v1/drafts/{id}/approve|reject` only
  after a click. The outcome banner reports `executed`, `already_executed`,
  `failed` (with the stable error code), or `already_processed`, then the queue
  refetches. Approval stays idempotent server-side: a retry cannot apply the side
  effect twice.

### Run Metrics (3.1.2b)
- Loads `GET /api/v1/analyses?limit=50` and renders one row per run: status,
  latency, tokens, estimated cost, and a **View trace** deep link.
- Trace links come from the API (`trace_url`) and are only advertised when
  `OBSERVABILITY_BACKEND=langfuse`; without `LANGFUSE_PROJECT_ID` the backend
  falls back to Langfuse's legacy `/trace/<id>` redirect. With tracing off the
  row still shows the persisted trace id plus an honest "tracing off" hint.
- A totals strip summarises the displayed rows (runs, completed, awaiting
  approval, failed, tokens, estimated cost).

## Theme

**Silk & Jade** — built straight from the COLOR.BEARS swatch card supplied for
this project: **Mist Linen `#FFF5EE`** page ground with a soft Blossom Silk glow
at the top and a faint Marine Jade pool near the bottom, **white** cloud panels,
and **Blossom Silk `#FFCAD4`** reserved for highlight surfaces (the
recommended-sprint card, its icon chip, and partial/must-have accents) paired
with deep wine ink (`#a8536c`, 5.1:1 on white). **Marine Jade `#20B2AA`** is the
brand hue, deepened to `#147D78` for filled controls and `#12766f` for
supported/verified semantics — the raw hex is used only for decorative washes,
never text. Body text is deep jade-charcoal `#173b38` (11.4:1 on linen), muted
`#4f6b68` (5.4:1), focus ring `#13605c`. Status is always carried by icon +
text, never color alone. The JSON diff uses a dark inset panel with both `+`/`−`
prefixes and distinct backgrounds, so it survives color-blindness and
forced-colors mode. The favicon/brand mark is a jade badge with a blossom dot and
linen checkmark.

## Accessibility & motion
- One `<main>` with a skip link; sequential headings; every interactive control is
  a native element or has `role`/`aria-*` wiring (`aria-expanded` on accordion
  toggles, `aria-busy` on loading regions, `role="status"` / `role="alert"` on
  async outcomes and advisory warnings).
- Status and diff changes are never conveyed by color alone (icons + text labels
  on verdicts, source types, priorities, draft statuses; `Added` / `Changed` /
  `Removed` / `Unchanged` are announced for every diff row).
- `<pre>` diff blocks are focusable scroll regions; every Approve/Reject button
  has a unique accessible name including the action type and target role.
- `prefers-reduced-motion` collapses transitions and summary-strip scrolling;
  `forced-colors: active` keeps borders, focus rings, and `details` markers;
  print CSS hides interactive chrome (including Approve/Reject) and prints the
  diff.

## Tests

`npm test` — 53 unit/component tests covering:
- report helpers and the API client (RFC-7807 problem parsing, relative URLs,
  batching/deduping of chunk-id requests);
- the approval preview library (forward-only tracker stages, preserved notes,
  advisory sprint warnings, JSON line diffs, decision outcome copy);
- run-metric formatting and aggregation;
- both 3.1.1 views and both 3.1.2 views against a mocked `lib/api` module.

jsdom caveat: `<details>` toggle semantics are unreliable, so the citation-expand
test drives the report-level expand/collapse-all control and asserts
`details.open` / `aria-expanded` instead of synthesized summary clicks.
