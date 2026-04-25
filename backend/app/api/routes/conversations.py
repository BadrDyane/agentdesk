"""Conversation endpoints — trace inspection."""
import uuid
from typing import Annotated, Any

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.db.models import AgentStep, Conversation, ToolCall
from app.db.session import get_session

router = APIRouter(prefix="/api/conversations", tags=["conversations"])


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


async def _run_replay_background(ticket_id: uuid.UUID, model_override: str | None) -> None:
    """Run replay in background with optional model override."""
    import os
    from app.agent.loop import run_agent_loop
    from app.db.models import Ticket
    from app.db.session import SessionLocal
    from app.config import settings

    # Temporarily override model if requested
    original_model = settings.model_primary
    if model_override:
        settings.model_primary = model_override

    session = SessionLocal()
    try:
        ticket = session.get(Ticket, ticket_id)
        if ticket:
            # Reset ticket status so the loop can process it
            from app.db.models import TicketStatus
            ticket.status = TicketStatus.pending
            session.flush()
            await run_agent_loop(session, ticket)
    finally:
        if model_override:
            settings.model_primary = original_model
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

    # The replay creates a new conversation for the same ticket
    background_tasks.add_task(_run_replay_background, conv.ticket_id, req.model_override)

    return ReplayOut(
        conversation_id=conv.id,
        parent_conversation_id=conv.id,
        message=f"Replay started for ticket {conv.ticket_id}" +
                (f" with model {req.model_override}" if req.model_override else ""),
    )