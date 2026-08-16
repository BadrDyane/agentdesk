"""Conversation endpoints — trace inspection."""
import logging
import uuid
from typing import Annotated, Any

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException
from pydantic import BaseModel
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.config import settings
from app.db.models import (
    AgentStep,
    Conversation,
    ConversationStatus,
    Ticket,
    TicketStatus,
    ToolCall,
)
from app.db.session import get_session

router = APIRouter(prefix="/api/conversations", tags=["conversations"])
logger = logging.getLogger(__name__)


class StepOut(BaseModel):
    id: uuid.UUID
    step_index: int
    step_type: str
    input: dict[str, Any]
    output: dict[str, Any]
    model: str | None
    tokens_in: int
    tokens_out: int
    cost_usd: float
    latency_ms: int | None

    class Config:
        from_attributes = True


class ToolCallOut(BaseModel):
    id: uuid.UUID
    tool_name: str
    args: dict[str, Any]
    result: dict[str, Any]
    error: str | None
    latency_ms: int | None

    class Config:
        from_attributes = True


class ConversationDetailOut(BaseModel):
    id: uuid.UUID
    ticket_id: uuid.UUID
    status: str
    final_decision: str | None
    model_primary: str | None
    total_tokens_in: int
    total_tokens_out: int
    total_cost_usd: float
    latency_ms: int | None
    confidence: float | None
    steps: list[StepOut]
    tool_calls: list[ToolCallOut]

    class Config:
        from_attributes = True


class ConversationSummaryOut(BaseModel):
    id: uuid.UUID
    ticket_id: uuid.UUID
    status: str
    final_decision: str | None
    total_cost_usd: float
    latency_ms: int | None
    confidence: float | None

    class Config:
        from_attributes = True


@router.get("/by-ticket/{ticket_id}", response_model=list[ConversationSummaryOut])
def get_conversations_by_ticket(
    ticket_id: uuid.UUID,
    session: Annotated[Session, Depends(get_session)],
):
    convs = (
        session.query(Conversation)
        .filter_by(ticket_id=ticket_id)
        .order_by(Conversation.created_at.desc())
        .all()
    )
    return convs


@router.get("/{conversation_id}", response_model=ConversationDetailOut)
def get_conversation(
    conversation_id: uuid.UUID,
    session: Annotated[Session, Depends(get_session)],
):
    conv = session.get(Conversation, conversation_id)
    if not conv:
        raise HTTPException(404, "Conversation not found")

    steps = (
        session.query(AgentStep)
        .filter_by(conversation_id=conversation_id)
        .order_by(AgentStep.step_index)
        .all()
    )

    tool_calls = (
        session.query(ToolCall)
        .filter_by(conversation_id=conversation_id)
        .order_by(ToolCall.created_at)
        .all()
    )

    return ConversationDetailOut(
        id=conv.id,
        ticket_id=conv.ticket_id,
        status=conv.status.value,
        final_decision=conv.final_decision.value if conv.final_decision else None,
        model_primary=conv.model_primary,
        total_tokens_in=conv.total_tokens_in,
        total_tokens_out=conv.total_tokens_out,
        total_cost_usd=float(conv.total_cost_usd),
        latency_ms=conv.latency_ms,
        confidence=float(conv.confidence) if conv.confidence else None,
        steps=[StepOut.model_validate(s) for s in steps],
        tool_calls=[ToolCallOut.model_validate(tc) for tc in tool_calls],
    )

class ReplayRequest(BaseModel):
    model_override: str | None = None


class ReplayOut(BaseModel):
    conversation_id: uuid.UUID
    parent_conversation_id: uuid.UUID
    message: str


async def _run_replay_background(
    ticket_id: uuid.UUID,
    replay_conversation_id: uuid.UUID,
) -> None:
    """Run a previously reserved replay conversation."""
    from app.agent.loop import run_agent_loop
    from app.db.session import SessionLocal

    session = SessionLocal()
    try:
        replay = session.get(Conversation, replay_conversation_id)
        if replay is None or replay.status != ConversationStatus.running:
            return

        ticket = session.get(Ticket, ticket_id)
        if ticket is None:
            replay.status = ConversationStatus.failed
            session.commit()
            return

        ticket.status = TicketStatus.pending
        session.flush()
        await run_agent_loop(
            session,
            ticket,
            model=replay.model_primary,
            conversation=replay,
        )
    except Exception:
        session.rollback()
        try:
            replay = session.get(Conversation, replay_conversation_id)
            if replay is not None and replay.status == ConversationStatus.running:
                replay.status = ConversationStatus.failed
                session.commit()
        except Exception:
            session.rollback()
            logger.exception(
                "Failed to release replay reservation",
                extra={"conversation_id": str(replay_conversation_id)},
            )
        raise
    finally:
        session.close()


@router.post("/{conversation_id}/replay", response_model=ReplayOut)
async def replay_conversation(
    conversation_id: uuid.UUID,
    req: ReplayRequest,
    session: Annotated[Session, Depends(get_session)],
    background_tasks: BackgroundTasks,
):
    """Re-run a conversation's ticket with optional model override."""
    conv = session.get(Conversation, conversation_id)
    if not conv:
        raise HTTPException(404, "Conversation not found")
    if conv.status == ConversationStatus.running:
        raise HTTPException(409, "Cannot replay a running conversation")

    replay = Conversation(
        id=uuid.uuid4(),
        ticket_id=conv.ticket_id,
        parent_conversation_id=conv.id,
        status=ConversationStatus.running,
        model_primary=req.model_override or settings.model_primary,
    )
    session.add(replay)
    try:
        session.commit()
    except IntegrityError:
        session.rollback()
        raise HTTPException(409, "A replay is already running for this ticket")

    background_tasks.add_task(_run_replay_background, conv.ticket_id, replay.id)

    return ReplayOut(
        conversation_id=replay.id,
        parent_conversation_id=conv.id,
        message=f"Replay started for ticket {conv.ticket_id}" +
                (f" with model {req.model_override}" if req.model_override else ""),
    )
