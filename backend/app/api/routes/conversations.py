"""Conversation endpoints — trace inspection."""
import uuid
from typing import Annotated, Any

from fastapi import APIRouter, Depends, HTTPException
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