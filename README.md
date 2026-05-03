# AgentDesk — Agentic AI for Customer Support Operations

> Autonomous multi-step AI agent that handles inbound customer support end-to-end: classifies, researches, drafts, validates, and either resolves or escalates — with full reasoning trace and live operator dashboard.

![Dashboard](docs/screenshots/dashboard.png)

---

## The Problem

Small and mid-sized businesses drown in repetitive support tickets — password resets, billing questions, plan changes, integration help. Hiring support staff costs $40K+/year. Existing chatbot solutions are either too dumb (rule-based bots that frustrate customers), too opaque (black-box AI with no audit trail), or too expensive (enterprise platforms with seat-based pricing).

**AgentDesk is a transparent, auditable AI agent** that integrates with a company's knowledge base and customer data, handles 60–80% of tickets autonomously, and hands off cleanly when it can't.

---

## How It Works

AgentDesk implements a **hand-rolled ReAct agent loop** (no LangChain, no frameworks) with explicit reasoning, tool use, and policy validation at every step:

```
Ticket arrives
    ↓
┌─ CLASSIFY ─── category, urgency, sentiment
│
├─ PLAN ──────── "What should I do next?"
│   ↓
├─ ACT ────────── Call tools (KB search, CRM lookup, order history)
│   ↓
├─ OBSERVE ────── Update context with tool results
│   ↓
│   (loop back to PLAN until ready to respond)
│
├─ DRAFT ──────── Generate customer-facing response grounded in context
│
├─ VALIDATE ───── Check draft against configurable policy rules
│
├─ SCORE ──────── Compute confidence from 3 components
│
└─ ROUTE ──────── Autonomous send (high confidence) or escalate (low/policy fail)
```

Every step is logged, costed, and visible in the operator dashboard in real time via Server-Sent Events.

---

## Key Features

### Agentic Reasoning Loop
Hand-rolled ReAct loop with full control over planning, tool dispatch, state management, and termination. No framework abstractions hiding the logic — every line is auditable.

### Tool Use
Three tools the agent calls autonomously based on ticket context:
- **KB Search** — semantic search over company documentation (ChromaDB + OpenAI embeddings)
- **CRM Lookup** — customer profile, plan, tenure, account flags
- **Order Lookup** — billing history, payment status, chargebacks

### Policy Engine
YAML-based policy DSL with 5 rule types:
- `forbid_phrases` — block responses containing banned text
- `require_phrases` — ensure responses include required elements
- `max_response_length` — enforce length limits
- `forbid_promises_above` — catch dollar-value commitments
- `llm_judge` — LLM-based semantic policy check (e.g., "must not promise delivery dates")

Deterministic rules run first (zero cost). LLM judge runs only if deterministic rules pass.

### Confidence-Based Routing
Three-component confidence score determines autonomous send vs. escalation:
- **Classifier certainty** (20% weight)
- **Retrieval relevance** (40% weight) — mean similarity of KB hits
- **Validation pass rate** (40% weight) — fraction of policy rules passed

Per-category multipliers adjust effective thresholds (password resets auto-resolve more easily than billing disputes).

Hard escalation rules override confidence: fraud-flagged accounts, policy violations, angry+urgent tickets always escalate regardless of score.

### Real-Time Operator Dashboard
Live SSE streaming shows every agent decision as it happens. No polling, no refresh — steps appear in the feed the moment they complete.

![Conversation Trace](docs/screenshots/conversation-trace.png)

### Escalation Queue
Escalated tickets land in a human review queue with:
- The AI's draft response pre-filled in an editor
- Full reasoning trace (why it escalated)
- One-click resolve or dismiss

![Escalation Queue](docs/screenshots/escalation-queue.png)

### Knowledge Base Management
Upload, list, and delete documentation. Documents are chunked (400-token windows with overlap), embedded via OpenAI, and stored in both PostgreSQL (source of truth) and ChromaDB (vector search).

![KB Manager](docs/screenshots/kb-manager.png)

### Cost Tracking
Every LLM call is tracked to 6 decimal places. Per-conversation cost breakdown shows exactly where tokens are spent. Hard cost budgets prevent runaway agent loops.

### Conversation Replay
Re-run any past ticket against a different model or prompt version. Creates a child conversation linked to the original — side-by-side comparison without mutating history.

### Webhook Intake
HMAC-SHA256 signed webhook endpoint for receiving tickets from external systems (email forwarding, Zapier, CRM integrations). Built-in idempotency via external_id deduplication.

---

## Architecture

```
┌──────────────────┐         ┌──────────────────────────────────────┐
│  Operator UI     │◄──SSE──│         FastAPI Backend               │
│  (React + Vite)  │         │                                      │
└──────────────────┘         │  ┌────────────────────────────────┐  │
                             │  │         Agent Loop              │  │
┌──────────────────┐         │  │  classify → plan → act →       │  │
│  Webhook /       │────────►│  │  observe → draft → validate → │  │
│  API Intake      │         │  │  score → route                 │  │
└──────────────────┘         │  └───────────────┬────────────────┘  │
                             │                  │                   │
                             │  ┌───────────────▼────────────────┐  │
                             │  │  Tool Registry                 │  │
                             │  │  kb_search ▪ crm ▪ orders      │  │
                             │  └───────────────┬────────────────┘  │
                             └──────────────────┼──────────────────┘
                                                │
                  ┌─────────────────┬───────────┼───────────┐
                  ▼                 ▼           ▼           ▼
           ┌──────────┐     ┌──────────┐  ┌────────┐  ┌─────────┐
           │ ChromaDB │     │PostgreSQL│  │ OpenAI │  │ Policy  │
           │  (KB)    │     │ (state)  │  │  API   │  │ Engine  │
           └──────────┘     └──────────┘  └────────┘  └─────────┘
```

---

## Tech Stack

| Layer | Technology |
|-------|-----------|
| **Backend** | FastAPI (Python 3.11), Pydantic v2, SQLAlchemy 2.0, Alembic |
| **Frontend** | React 18 + Vite, pure CSS variables, Server-Sent Events |
| **Databases** | PostgreSQL 15 (state, logs, conversations), ChromaDB (KB embeddings) |
| **AI** | OpenAI GPT-4o-mini (primary), GPT-4o (escalation), text-embedding-3-small |
| **Infrastructure** | Docker Compose, multi-stage Dockerfile (dev + prod targets) |

No UI libraries. No LangChain. No abstractions hiding the reasoning. Every architectural decision is intentional and documented.

---

## Demo: Heliograph Support Agent

AgentDesk ships with a complete demo for **Heliograph**, a fictional team scheduling SaaS. The demo includes:

- **6 knowledge base documents** covering onboarding, billing, plans, integrations, troubleshooting, and cancellation policy
- **12 customer personas** with realistic profiles (happy customers, churned users, fraud-flagged accounts, plan upgrade requests)
- **10 billing records** with various statuses (paid, failed, chargeback, canceled)
- **6 scripted demo tickets** designed to showcase different agent behaviors

### Demo Scenarios

| Ticket | Customer | Expected Outcome |
|--------|----------|-----------------|
| "I forgot my password again" | Raj Mehta (repeat resets) | ✅ Auto-resolved — KB-grounded response + password manager suggestion |
| "How do I connect Slack?" | Sarah Chen (Business plan) | ✅ Auto-resolved — integration docs pulled from KB |
| "I want a full refund" | Marcus Tran (canceled) | ⚠️ Escalated — refund policy requires human judgment |
| "Update billing email" | Priya Shah (fraud-flagged) | ⚠️ Escalated — fraud flag forces human review |
| "We need SSO" | Anya Volkov (Team plan) | ✅ Auto-resolved — KB explains SSO is Business-tier |
| "Double booking AGAIN" | Leilani Park (angry) | ⚠️ Escalated — angry sentiment + urgent priority |

---

## AI Draft Quality

The agent doesn't just retrieve information — it synthesizes context from multiple tools into a natural, professional response. Here's a real output for Raj's password reset:

![Draft Response](docs/screenshots/draft-response.png)

The agent used the CRM profile (noted Raj's 3 resets this month) AND the KB docs (password reset steps from troubleshooting guide) to write a response that both answers the immediate question and addresses the underlying pattern.

---

## Local Development

### Prerequisites

- Docker Desktop
- Node.js 20+
- Python 3.11 (for IDE autocomplete only — backend runs in Docker)

### First-Time Setup

```powershell
# 1. Clone
git clone https://github.com/BadrDyane/agentdesk.git
cd agentdesk

# 2. Configure environment
cd backend
Copy-Item .env.example .env
# Edit .env — add your OPENAI_API_KEY
cd ..

# 3. Start infrastructure + backend
docker compose build backend
docker compose up -d

# 4. Run database migrations
docker compose exec backend alembic upgrade head

# 5. Seed the knowledge base
docker compose exec backend python -m app.scripts.seed_kb

# 6. Seed the support policy
docker compose exec backend python -m app.scripts.seed_policy

# 7. Start the frontend (separate terminal)
cd frontend
npm install
npm run dev
```

Open `http://localhost:5173` — you should see the AgentDesk dashboard.

### Submit a Test Ticket

```powershell
docker compose exec backend python -m app.scripts.submit_ticket "I forgot my password" "Can you help me reset it? This is the third time this month." "raj.mehta@example.com"
```

Watch the dashboard — events stream in real time as the agent classifies, plans, calls tools, drafts, validates, scores, and routes.

### Webhook Example

```powershell
# Generate HMAC signature and send webhook
docker compose exec backend python -c "
import hmac, hashlib, json, httpx
payload = json.dumps({
    'subject': 'Payment failed',
    'body': 'My card was declined',
    'customer_email': 'fatima.alrashid@example.com',
    'external_id': 'ext-001'
})
sig = hmac.new(b'replace-me', payload.encode(), hashlib.sha256).hexdigest()
r = httpx.post('http://localhost:8000/api/webhooks/intake',
    content=payload,
    headers={'Content-Type': 'application/json', 'X-Webhook-Signature': sig},
    timeout=10)
print(r.status_code, r.text)
"
```

### Common Commands

```powershell
# View backend logs
docker compose logs backend --tail 50 -f

# Run a specific ticket through the agent
docker compose exec backend python -m app.scripts.run_ticket <ticket-id>

# Access the database
docker exec agentdesk-postgres psql -U agentdesk -d agentdesk

# Rebuild backend (after pyproject.toml changes)
docker compose build --no-cache backend
docker compose up -d --force-recreate backend
```

### Ports

| Service | Port |
|---------|------|
| Frontend (Vite) | 5173 |
| Backend (FastAPI) | 8000 |
| PostgreSQL | 5433 |
| ChromaDB | 8010 |

---

## API Reference

### Tickets
- `POST /api/tickets/` — create ticket (triggers agent loop)
- `GET /api/tickets/` — list tickets
- `GET /api/tickets/{id}` — get ticket detail

### Conversations
- `GET /api/conversations/{id}` — full trace with steps and tool calls
- `GET /api/conversations/by-ticket/{ticket_id}` — conversations for a ticket
- `POST /api/conversations/{id}/replay` — replay with optional model override

### Escalations
- `GET /api/escalations/` — list escalation queue
- `GET /api/escalations/{id}` — escalation detail
- `POST /api/escalations/{id}/resolve` — resolve or dismiss

### Knowledge Base
- `POST /api/kb/documents` — upload document (multipart)
- `GET /api/kb/documents` — list documents
- `DELETE /api/kb/documents/{id}` — delete document + chunks

### Webhooks
- `POST /api/webhooks/intake` — HMAC-signed ticket intake

### Streaming
- `GET /api/streams/dashboard` — SSE global event stream
- `GET /api/streams/conversations/{id}` — SSE per-conversation stream

### Health
- `GET /health` — system health check

---

## Project Structure

```
agentdesk/
├── docker-compose.yml          # Postgres + ChromaDB + Backend
├── docs/
│   ├── personas.md             # 12 locked customer personas
│   ├── kb/                     # Heliograph knowledge base (6 docs)
│   └── screenshots/            # README screenshots
├── backend/
│   ├── Dockerfile              # Multi-stage (dev + prod targets)
│   ├── pyproject.toml
│   ├── alembic.ini
│   └── app/
│       ├── main.py             # FastAPI app, router wiring
│       ├── config.py           # Pydantic settings from .env
│       ├── core/               # Structured JSON logging
│       ├── db/                 # SQLAlchemy models, session, migrations
│       ├── llm/                # Direct REST OpenAI client + pricing
│       ├── kb/                 # Chunker, ingest pipeline, Chroma client
│       ├── tools/              # Tool registry, kb_search, CRM, orders
│       ├── agent/              # Classifier, planner, drafter, validator,
│       │                       # scorer, router, state, loop orchestrator
│       ├── policy/             # YAML DSL parser + evaluation engine
│       ├── prompts/            # Prompt template registry
│       ├── streaming/          # Abstract EventBus + in-process impl
│       ├── api/routes/         # REST + SSE endpoints
│       └── scripts/            # CLI tools (seed, submit, run, smoke tests)
└── frontend/
    ├── package.json
    └── src/
        ├── App.jsx             # Hash router, nav bar
        ├── api/                # HTTP client + SSE subscriptions
        ├── pages/              # Dashboard, TicketDetail, Escalations,
        │                       # ConversationDetail, KBManager
        └── styles/             # Pure CSS (dark theme, CSS variables)
```

---

## Design Decisions

### Why no LangChain?
LangChain hides reasoning behind abstractions that are pleasant to write and miserable to debug. For a system whose core value is transparency and auditability, every loop iteration, every tool call, every state transition must be readable top-to-bottom. 200 extra lines of code for full control over behavior, debugging, and cost tracking.

### Why direct OpenAI REST calls?
The OpenAI Python SDK has SSL/httpx issues on Windows and adds an unnecessary abstraction layer. Direct REST via httpx gives us exact control over the request/response cycle and makes cost tracking trivial — we have the raw usage data at call time.

### Why PostgreSQL + ChromaDB (not just ChromaDB)?
PostgreSQL is the system of record. ChromaDB is a vector search index. If Chroma gets out of sync, we re-derive from Postgres. Chunk text, document metadata, and all operational data live in Postgres. Chroma only holds embeddings and is treated as a cache that happens to support similarity search.

### Why in-process EventBus?
v1 runs a single uvicorn worker. An in-process asyncio pub/sub bus is sufficient and avoids a Redis dependency. The bus is built against an abstract interface — swapping to Redis pub/sub for multi-worker deployments is a one-file change.

### Why confidence breakdown stored on conversations?
Raw component scores (classifier, retrieval, validation) are persisted alongside the final confidence score. After 20-30 real runs, this data lets us empirically tune the formula weights instead of guessing.

---

## Cost Analysis

Typical per-ticket cost breakdown (gpt-4o-mini):

| Step | Tokens | Cost |
|------|--------|------|
| Classify | ~350 | $0.000076 |
| Plan (2-3 calls) | ~1500 | $0.000350 |
| KB Embed | ~10 | $0.000000 |
| Draft | ~700 | $0.000170 |
| LLM Judge | ~200 | $0.000046 |
| **Total** | **~2800** | **$0.000650** |

That's **$0.65 per 1,000 tickets**. A human support agent costs ~$20/hour and handles ~8-10 tickets/hour. AgentDesk resolves the easy 60-80% for pennies.

---

## What This Project Demonstrates

- **Agentic system design** — planning loops, tool use, state management, termination guards
- **Production AI engineering** — cost control, observability, validation, fallbacks
- **Hand-rolled orchestration** — no frameworks, full understanding of every line
- **Real-time systems** — SSE streaming, async event bus
- **Policy-as-code** — declarative guardrails, separation of business logic from prompts
- **Operational maturity** — structured logging, cost tracking, conversation replay, audit trails

This isn't a chatbot wrapper. It's a system that demonstrates the engineer can ship AI products that businesses actually trust in production.

---

## Freelance Service Angle

**Custom AI Agent Development — $2,500–$8,000 per build**

AgentDesk is the foundation for a productized service offering:
- Discovery call to map client's ticket categories and policies
- 1-week build customizing the agent to client's KB and CRM
- 2-week supervised rollout with confidence threshold tuning
- Optional retainer for monitoring, prompt updates, and policy adjustments

Target clients: SMB e-commerce, bootstrapped SaaS, agencies looking to white-label support automation.

---

## Future Extensions

- Server-Sent Events dashboard with per-conversation live trace
- Multi-channel intake (Slack, WhatsApp, Intercom)
- Active learning loop — escalated tickets become training data
- Self-hosted LLM option (Llama 3.1) for privacy-sensitive clients
- A/B testing framework for prompts and models
- SLA-aware routing — prioritize by customer tier

---

## License

This project is part of a professional portfolio. All rights reserved.

---

**Built by [Badr Dyane](https://github.com/BadrDyane)** — Full-Stack AI & Automation Engineer