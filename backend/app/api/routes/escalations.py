"""Escalation queue endpoints."""
import uuid
from datetime import datetime, timezone
from typing import Annotated, Any

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.db.models import Escalation, EscalationStatus, Conversation, Ticket, TicketStatus
from app.db.session import get_session

router = APIRouter(prefix="/api/escalations", tags=["escalations"])


class EscalationOut(BaseModel):
    id: uuid.UUID
    conversation_id: uuid.UUID
    status: str
    assigned_to: str | None
    draft_response: str
    reasoning_summary: str
    resolved_response: str | None
    resolved_at: str | None
    ticket_subject: str | None = None
    ticket_email: str | None = None
    confidence: float | None = None

    class Config:
        from_attributes = True


class ResolveRequest(BaseModel):
    response: str
    dismiss: bool = False


@router.get("/", response_model=list[EscalationOut])
def list_escalations(
    session: Annotated[Session, Depends(get_session)],
    status_filter: str | None = None,
    limit: int = 50,
):
    query = session.query(Escalation).order_by(Escalation.created_at.desc()).limit(limit)
    if status_filter:
        try:
            es = EscalationStatus(status_filter)
            query = query.filter(Escalation.status == es)
        except ValueError:
            raise HTTPException(400, f"Invalid status: {status_filter}")

    escalations = query.all()
    results = []
    for esc in escalations:
        conv = session.get(Conversation, esc.conversation_id)
        ticket = session.get(Ticket, conv.ticket_id) if conv else None
        results.append(EscalationOut(
            id=esc.id,
            conversation_id=esc.conversation_id,
            status=esc.status.value,
            assigned_to=esc.assigned_to,
            draft_response=esc.draft_response,
            reasoning_summary=esc.reasoning_summary,
            resolved_response=esc.resolved_response,
            resolved_at=str(esc.resolved_at) if esc.resolved_at else None,
            ticket_subject=ticket.subject if ticket else None,
            ticket_email=ticket.customer_email if ticket else None,
            confidence=float(conv.confidence) if conv and conv.confidence else None,
        ))
    return results


@router.get("/{escalation_id}", response_model=EscalationOut)
def get_escalation(
    escalation_id: uuid.UUID,
    session: Annotated[Session, Depends(get_session)],
):
    esc = session.get(Escalation, escalation_id)
    if not esc:
        raise HTTPException(404, "Escalation not found")

    conv = session.get(Conversation, esc.conversation_id)
    ticket = session.get(Ticket, conv.ticket_id) if conv else None

    return EscalationOut(
        id=esc.id,
        conversation_id=esc.conversation_id,
        status=esc.status.value,
        assigned_to=esc.assigned_to,
        draft_response=esc.draft_response,
        reasoning_summary=esc.reasoning_summary,
        resolved_response=esc.resolved_response,
        resolved_at=str(esc.resolved_at) if esc.resolved_at else None,
        ticket_subject=ticket.subject if ticket else None,
        ticket_email=ticket.customer_email if ticket else None,
        confidence=float(conv.confidence) if conv and conv.confidence else None,
    )


@router.post("/{escalation_id}/resolve", response_model=EscalationOut)
def resolve_escalation(
    escalation_id: uuid.UUID,
    req: ResolveRequest,
    session: Annotated[Session, Depends(get_session)],
):
    esc = session.get(Escalation, escalation_id)
    if not esc:
        raise HTTPException(404, "Escalation not found")

    if esc.status in (EscalationStatus.resolved, EscalationStatus.dismissed):
        raise HTTPException(400, f"Escalation already {esc.status.value}")

    esc.status = EscalationStatus.dismissed if req.dismiss else EscalationStatus.resolved
    esc.resolved_response = req.response
    esc.resolved_at = datetime.now(timezone.utc)

    # Update ticket status
    conv = session.get(Conversation, esc.conversation_id)
    if conv:
        ticket = session.get(Ticket, conv.ticket_id)
        if ticket:
            ticket.status = TicketStatus.resolved_auto  # resolved by human

    session.commit()
    session.refresh(esc)

    return get_escalation(escalation_id, session)