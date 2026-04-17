"""Ticket intake endpoints."""
import uuid
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel, EmailStr
from sqlalchemy.orm import Session

from app.db.models import Ticket, TicketChannel, TicketStatus
from app.db.session import get_session

router = APIRouter(prefix="/api/tickets", tags=["tickets"])


class TicketCreateRequest(BaseModel):
    subject: str
    body: str
    customer_email: str
    channel: str = "api"
    external_id: str | None = None


class TicketOut(BaseModel):
    id: uuid.UUID
    subject: str
    body: str
    customer_email: str
    channel: str
    status: str
    external_id: str | None

    class Config:
        from_attributes = True


@router.post("/", response_model=TicketOut, status_code=status.HTTP_201_CREATED)
def create_ticket(
    req: TicketCreateRequest,
    session: Annotated[Session, Depends(get_session)],
):
    """Create a new support ticket."""
    try:
        channel = TicketChannel(req.channel)
    except ValueError:
        raise HTTPException(400, f"Invalid channel: {req.channel}")

    ticket = Ticket(
        channel=channel,
        subject=req.subject,
        body=req.body,
        customer_email=req.customer_email,
        external_id=req.external_id,
    )
    session.add(ticket)
    session.commit()
    session.refresh(ticket)
    return ticket


@router.get("/", response_model=list[TicketOut])
def list_tickets(
    session: Annotated[Session, Depends(get_session)],
    status_filter: str | None = None,
    limit: int = 50,
):
    """List tickets, optionally filtered by status."""
    query = session.query(Ticket).order_by(Ticket.created_at.desc()).limit(limit)
    if status_filter:
        try:
            ts = TicketStatus(status_filter)
            query = query.filter(Ticket.status == ts)
        except ValueError:
            raise HTTPException(400, f"Invalid status: {status_filter}")
    return query.all()


@router.get("/{ticket_id}", response_model=TicketOut)
def get_ticket(
    ticket_id: uuid.UUID,
    session: Annotated[Session, Depends(get_session)],
):
    ticket = session.get(Ticket, ticket_id)
    if not ticket:
        raise HTTPException(404, "Ticket not found")
    return ticket