# AgentDesk

Agentic AI system for customer support operations. Classifies, researches,
drafts, validates, and either resolves or escalates incoming tickets with
full reasoning trace.

Fictional demo company: **Heliograph** (team scheduling SaaS).

## Stack

- Backend: FastAPI (Python 3.11), SQLAlchemy 2.0, Pydantic v2
- Frontend: React + Vite, pure CSS variables
- Databases: PostgreSQL 15, ChromaDB
- AI: OpenAI GPT-4o-mini / GPT-4o (direct REST)

## Local development

### Prerequisites

- Docker Desktop (Hyper-V backend)
- Python 3.11
- Node.js 20+

### First-time setup

```powershell
# 1. Start infra
docker compose up -d

# 2. Backend
cd backend
py -3.11 -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -e ".[dev]"
Copy-Item .env.example .env
# Edit .env with your OPENAI_API_KEY
uvicorn app.main:app --reload --port 8000

# 3. Frontend (new terminal)
cd frontend
npm install
npm run dev
```

Then open http://localhost:5173 — you should see all three health
checks green.

## Running locally

   Backend runs **inside Docker** (not from local venv) because Windows'
   wslrelay intercepts Docker-exposed ports on IPv6 localhost, which
   prevents local httpx/chromadb clients from reliably reaching the
   Chroma container. All three services come up with:

       docker compose up -d

   To run scripts or execute commands against the backend:

       docker compose exec backend python -m app.scripts.<script_name>
       docker compose exec backend <any command>

   Frontend still runs locally via `npm run dev` as before. The local
   Python venv is useful for IDE autocomplete only.

## Project structure

- `backend/` — FastAPI app, migrations, agent loop
- `frontend/` — React + Vite operator dashboard
- `docs/personas.md` — locked seed personas (source of truth for Phase 3)
- `docker-compose.yml` — Postgres + ChromaDB for local dev

## Phase status

- [x] Phase 0 — Scaffolding & infra
- [x] Phase 1 — DB schema, migrations, LLM client, cost meter
- [x] Phase 2 — KB ingestion + ChromaDB + kb_search tool
- [x] Phase 3 — Mock CRM + mock orders + tool registry + classifier
- [x] Phase 4 — Agent loop core
- [ ] Phase 5 — Policy DSL + validator + scorer + router
- [ ] Phase 6 — SSE streaming + operator dashboard
- [ ] Phase 7 — Replay + prompt versioning UI + escalation queue UI + KB UI
- [ ] Phase 8 — Webhook intake + Docker prod build + Railway deploy