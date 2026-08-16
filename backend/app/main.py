from fastapi import Depends, FastAPI
from fastapi.middleware.cors import CORSMiddleware
from sqlalchemy import create_engine, text

from app.api.routes import kb as kb_router
from app.api.routes import tickets as tickets_router
from app.api.routes import conversations as conversations_router
from app.api.routes import streams as streams_router
from app.api.routes import escalations as escalations_router
from app.api.routes import webhooks as webhooks_router
from app.config import settings
from app.core.auth import require_operator
from app.core.logging import configure_logging

configure_logging(settings.log_level)

app = FastAPI(title="AgentDesk", version="0.1.0")

app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.cors_origins_list,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

# These routers serve the operator application and expose customer or internal
# operational data. Keeping the dependency at the router boundary makes new
# endpoints in these groups protected by default.
operator_dependencies = [Depends(require_operator)]
app.include_router(kb_router.router, dependencies=operator_dependencies)
app.include_router(tickets_router.router, dependencies=operator_dependencies)
app.include_router(conversations_router.router, dependencies=operator_dependencies)
app.include_router(streams_router.router, dependencies=operator_dependencies)
app.include_router(escalations_router.router, dependencies=operator_dependencies)

# External intake retains its independent HMAC authentication boundary.
app.include_router(webhooks_router.router)

# Sync engine is fine for a one-shot health probe. Phase 1 introduces the
# async session for real work.
_engine = create_engine(settings.database_url, pool_pre_ping=True)


@app.get("/health")
async def health():
    db_status = "ok"
    try:
        with _engine.connect() as conn:
            conn.execute(text("SELECT 1"))
    except Exception as e:
        db_status = f"error: {type(e).__name__}"

    overall = "ok" if db_status == "ok" else "degraded"
    return {"status": overall, "db": db_status, "chroma": "not_probed"}
