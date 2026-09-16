# AgentDesk

AgentDesk is an independently built AI-assisted customer-support operations demo and reference implementation by [Badr Dyane](https://github.com/BadrDyane). It exposes an explicit, inspectable pipeline that classifies a ticket, plans work, uses retrieval or demo tools, drafts and validates a response, scores confidence, and routes the draft to an internal auto-resolution state or a human-review escalation.

AgentDesk is a portfolio project, not a deployed SaaS or a proven production system. Its CRM and order tools are deterministic demo adapters; it has no live CRM, billing, helpdesk, or outbound customer-message delivery integration.

![AgentDesk dashboard using fictional Heliograph demo data](docs/screenshots/dashboard.png)

## What it demonstrates

- Explicit agent orchestration without an agent framework
- PostgreSQL persistence for tickets, conversations, traces, policies, and replay lineage
- Chroma-backed knowledge-base retrieval with OpenAI embeddings when configured
- Structured decision traces with model, token, latency, tool-call, policy, and cost metadata
- Deterministic policy checks plus bounded LLM policy evaluation
- Fail-safe routing when the planner or policy result is uncertain, or a tool failure remains unresolved
- Confidence-based routing to an internal auto-resolution state or operator escalation
- Per-execution replay model selection and a PostgreSQL-backed in-flight replay invariant
- Separate operator bearer-token and webhook HMAC boundaries
- Deterministic tests plus real PostgreSQL 15 integration verification

## Operator workflow

A ticket enters through the operator API or the independently authenticated webhook. The backend persists the ticket, executes the agent pipeline, emits process-local Server-Sent Events (SSE), and records the resulting trace. High-confidence drafts that clear the configured safeguards reach an internal `autonomous_send` decision state; other drafts enter the operator escalation queue.

`autonomous_send` is a routing decision inside AgentDesk. This repository does not send email or deliver a response to a customer-facing system.

### Structured conversation trace

![Conversation decision trace with fictional demo identity and example demo output](docs/screenshots/conversation-trace.png)

### Human-review escalation

![Escalation queue using fictional Heliograph demo data](docs/screenshots/escalation-queue.png)

### Knowledge-base management

![Knowledge-base manager showing fictional Heliograph documents](docs/screenshots/kb-manager.png)

## Agent pipeline

```text
classify
   ↓
plan → tool call → observe ─┐
   ↑                       │
   └───────────────────────┘
   ↓
draft
   ↓
validate / policy
   ↓
confidence
   ↓
route → internal auto-resolution state or human review
```

Each stage produces a structured execution record rather than exposing hidden chain-of-thought. The persisted trace includes stage inputs/outputs, selected model, token usage, explicit execution cost, latency, tool calls, policy results, confidence, and final routing decision.

The tested fail-safe boundaries are intentionally conservative:

- structurally invalid or unavailable planner output prevents auto-resolution;
- an uncertain LLM policy-judge result prevents auto-resolution;
- a confirmed blocking policy violation escalates;
- a retained unresolved tool failure prevents auto-resolution; and
- existing hard rules and confidence thresholds can independently require escalation.

These controls are engineering safeguards for this demo, not a claim of comprehensive AI safety or regulatory compliance.

## Tools and retrieval

### Implemented capabilities

- **Knowledge-base retrieval:** documents are chunked, embedded through the configured OpenAI boundary, indexed in ChromaDB, and represented in PostgreSQL as the operational source of truth.
- **OpenAI chat and embeddings:** a direct HTTP client is used when valid API access is configured.
- **PostgreSQL persistence:** operational state, traces, replay lineage, policies, escalations, and KB metadata are stored through SQLAlchemy and Alembic migrations.

### Deterministic demo adapters

- **CRM lookup:** reads fictional Heliograph customer profiles from an in-repository deterministic fixture.
- **Order lookup:** reads fictional Heliograph billing records from an in-repository deterministic fixture.

### Not implemented

- Live CRM connector
- Live billing or payment connector
- Helpdesk connector
- Outbound email or customer-message delivery

The tool registry provides extension points, but those external integrations are not part of this repository.

## Policy, confidence, and escalation

The policy engine supports deterministic checks for forbidden/required phrases, response length, and bounded monetary promises, plus an optional LLM judge for semantic criteria. Deterministic checks run first. LLM-judge uncertainty is represented separately from a confirmed pass or violation and routes fail-safe.

Routing combines classifier certainty, retrieval relevance, and validation results with category-aware thresholds. Hard conditions—such as blocking policy outcomes or configured risk rules—override confidence. Escalated tickets appear in an operator queue with the draft and decision trace available for review.

## Replay

The backend replay endpoint creates a child conversation with immediate-parent lineage and optional per-execution model selection. Source conversations remain unchanged, and each replay receives its own persisted trace and accounting. A PostgreSQL partial unique index allows only one running replay for a ticket at a time; real concurrent transactions were used to verify this invariant.

Replay execution uses in-process background work. There is no replay-comparison UI, durable job queue, or automatic recovery workflow for a stale running reservation after process loss.

## Observability and execution cost

AgentDesk persists:

- `AgentStep` records for pipeline stages;
- `ToolCall` records for tool arguments, results, failures, latency, and explicit tool cost;
- policy violations and uncertainty outcomes;
- model and prompt-version references;
- token counts, latency, confidence, and final decision; and
- per-conversation execution-cost totals.

Recorded cost is derived from provider-reported token usage and the repository's static model-pricing table, plus explicit supported tool costs such as KB embedding usage. It excludes hosting, PostgreSQL, ChromaDB, CPU, memory, network, monitoring, and human-review costs. It is accounting evidence, not a business-savings or ROI estimate.

## Architecture

See [docs/architecture.md](docs/architecture.md) for the reviewable Mermaid diagram, trust boundaries, persistence model, and implemented/demo/not-implemented legend.

At runtime, the trusted operator browser calls bearer-protected FastAPI routes over REST and fetch-based SSE. External webhook callers use a separate HMAC-SHA256 boundary. PostgreSQL is the operational system of record; ChromaDB is the vector index; OpenAI is a configured external provider; CRM and order lookups are deterministic demo adapters. The SSE event bus is in-process, single-worker, and non-durable.

## Technology stack

| Area | Technology and verified scope |
|---|---|
| Backend | Python 3.11, FastAPI 0.115.x, Pydantic 2, SQLAlchemy 2, Alembic |
| Frontend | React 19.2.4, Vite 8, JavaScript, CSS |
| Persistence | PostgreSQL 15 family; integration verification used PostgreSQL 15.17 |
| Retrieval | ChromaDB vector index and OpenAI `text-embedding-3-small` when configured |
| Models | Configurable OpenAI-compatible chat boundary; defaults name `gpt-4o-mini` and `gpt-4o` |
| Streaming | Fetch-based SSE over an in-process `EventBus` |
| Testing | pytest, pytest-asyncio, guarded real-PostgreSQL integration tests, Ruff, ESLint, Vite build |
| Local infrastructure | Docker Compose for PostgreSQL, ChromaDB, and the development backend |

## Local setup

### Prerequisites

- Docker Desktop with Docker Compose
- Node.js 20.19+ or 22.12+ (matching Vite 8's engine requirement)
- A valid OpenAI API key for normal agent execution and KB ingestion

The application has no offline model fallback. The deterministic test suite does not make live OpenAI or Chroma calls, but normal agent and KB workflows require configured external access.

### 1. Configure backend and frontend environments

From the repository root in PowerShell:

```powershell
Copy-Item backend/.env.example backend/.env
Copy-Item frontend/.env.example frontend/.env
```

Edit the two untracked files before starting the application:

- Set `OPENAI_API_KEY` in `backend/.env` to a valid key.
- Generate a strong random operator token. Set the same value as `OPERATOR_BEARER_TOKEN` in `backend/.env` and `VITE_OPERATOR_BEARER_TOKEN` in `frontend/.env`.
- Generate a different strong random value for `WEBHOOK_HMAC_SECRET` in `backend/.env`.

Do not reuse the operator token as the webhook secret. A blank operator token or the legacy `replace-me` value fails closed. The example webhook value is public and must be replaced before webhook use. These `.env` files are ignored by Git; never commit them.

### 2. Start the local services and backend

```powershell
docker compose build backend
docker compose up -d postgres chroma backend
docker compose exec backend alembic upgrade head
```

This Compose topology is for local development. It starts the backend with reload enabled and does not provide a production deployment, TLS termination, secret manager, durable job queue, or multi-worker event transport.

### 3. Seed the fictional demo

```powershell
docker compose exec backend python -m app.scripts.seed_policy
docker compose exec backend python -m app.scripts.seed_kb
```

Policy seeding writes the fictional Heliograph support policy to PostgreSQL. KB seeding reads the six files in `docs/kb/`, calls the configured embedding provider, stores KB metadata/chunks in PostgreSQL, and writes vectors to ChromaDB. CRM and order fixtures are already defined in the deterministic demo adapters and require no external service.

### 4. Start the frontend

In a separate PowerShell terminal:

```powershell
Set-Location frontend
npm ci
npm run dev
```

Open `http://localhost:5173`. The frontend calls the backend at `http://localhost:8000`.

## Authentication and security boundaries

### Operator API

Ticket, conversation, replay, escalation, KB, and SSE operator routes require one configured shared bearer token. The frontend attaches `VITE_OPERATOR_BEARER_TOKEN` to REST and fetch-based SSE requests.

Vite embeds this value in the browser bundle. This design is suitable only for a trusted local/operator-demo context. It is not production multi-user authentication, RBAC, tenancy, session management, or secret isolation.

### Webhook intake

`POST /api/webhooks/intake` uses a separate HMAC-SHA256 signature over the raw request body and supports external-ID deduplication backed by a database uniqueness constraint. It does not use the operator bearer token.

The public example secret is not secure. Configure a distinct random `WEBHOOK_HMAC_SECRET` before calling the endpoint.

For vulnerability reporting, see [SECURITY.md](SECURITY.md).

## Verification

Accepted engineering verification at commit `7a86f603708ede2ce0171ddf2c35ab18a01e25a1`:

- **94 deterministic/unit backend tests passed** without live external services.
- **8 PostgreSQL integration tests passed** against an isolated disposable PostgreSQL 15.17 database.
- **102 combined backend tests passed** in one run with no skips.
- Frontend lint and production build passed.
- Python compile/import checks passed.
- Changed-file Ruff and `git diff --check` passed.
- Alembic upgrade → downgrade → re-upgrade and offline SQL generation passed.
- The PostgreSQL suite verified schema/catalog state, ORM persistence, replay lineage, concurrent replay uniqueness, rollback recovery, and a deterministic persisted agent trace.

### Deterministic/unit backend suite

```powershell
Set-Location backend
python -m pytest tests --ignore=tests/integration -q
```

### PostgreSQL integration suite

The integration suite runs migrations and teardown. Use **only a new, empty, disposable PostgreSQL 15 database**. Never point these commands at the normal `agentdesk` database or any database containing data you need.

The guard requires:

- `AGENTDESK_TEST_DATABASE_URL` to be present;
- `DATABASE_URL` to exactly match it;
- the `postgresql+psycopg` driver;
- a database name containing `test` and not equal to `postgres`, `agentdesk`, `template0`, or `template1`; and
- an empty database before migrations.

Example environment shape—replace every bracketed field with credentials for a disposable local test database:

```powershell
$env:AGENTDESK_TEST_DATABASE_URL = 'postgresql+psycopg://<test-user>:<test-password>@127.0.0.1:<port>/agentdesk_test'
$env:DATABASE_URL = $env:AGENTDESK_TEST_DATABASE_URL
$env:OPENAI_API_KEY = 'test-placeholder-not-used-by-integration-suite'
$env:OPERATOR_BEARER_TOKEN = 'test-placeholder-not-used-outside-tests'

python -m pytest tests/integration -q
python -m pytest -q
```

The integration tests use deterministic model/tool behavior and do not call OpenAI. Expected results are 8 integration cases and 102 combined cases.

### Frontend checks

```powershell
Set-Location frontend
npm ci
npm run lint
npm run build
```

These results do not represent load testing, penetration testing, browser end-to-end testing, live OpenAI reliability, live CRM/billing reliability, or distributed-system guarantees.

## Demo scope and limitations

- Heliograph, its personas, orders, KB documents, and all `example.com` identities are fictional material created for AgentDesk.
- CRM and order tools are deterministic fixtures, not live integrations.
- Normal chat and embedding paths require configured OpenAI access; KB retrieval requires ChromaDB.
- No outbound response-delivery connector is implemented.
- Operator authentication is a shared-token boundary for a trusted context, not a multi-tenant identity system.
- SSE uses a process-local, non-durable event bus intended for a single backend worker.
- Background agent/replay work is in-process rather than a durable job system.
- There is no automation-rate, ROI, load, provider-reliability, or response-quality benchmark.
- Replay is a backend capability with persisted traces; there is no replay-comparison UI.

## Repository layout

```text
agentdesk/
├── backend/                 FastAPI app, agent pipeline, migrations, tests
├── frontend/                React/Vite trusted-operator demo UI
├── docs/
│   ├── architecture.md      Architecture and boundary diagram
│   ├── kb/                  Fictional Heliograph knowledge base
│   ├── personas.md          Fictional demo personas and orders
│   └── screenshots/         Fictional demonstration captures
├── ASSETS.md                Demo and asset provenance
├── SECURITY.md              Private security-reporting guidance
└── docker-compose.yml       Local PostgreSQL, ChromaDB, and backend
```

## Authorship

AgentDesk was independently designed and built from the ground up by **Badr Dyane**. It is not sponsored by, derived from, or presented on behalf of a client, employer, educational institution, or customer.

## License

AgentDesk is available under the [MIT License](LICENSE).
