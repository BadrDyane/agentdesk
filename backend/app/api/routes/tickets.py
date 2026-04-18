"""Ticket intake endpoints."""
import logging
import uuid
from typing import Annotated

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, status
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.db.models import Ticket, TicketChannel, TicketStatus
from app.db.session import get_session, SessionLocal

router = APIRouter(prefix="/api/tickets", tags=["tickets"])
logger = logging.getLogger(__name__)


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


async def _run_loop_background(ticket_id: uuid.UUID) -> None:
    """Run the agent loop in a background task with its own DB session."""
    from app.agent.loop import run_agent_loop

    session = SessionLocal()
    try:
        ticket = session.get(Ticket, ticket_id)
        if ticket is None:
            logger.error("Background loop: ticket not found", extra={"ticket_id": str(ticket_id)})
            return
        await run_agent_loop(session, ticket)
    except Exception as e:
        logger.error(
            "Background loop failed",
            extra={"ticket_id": str(ticket_id), "error": str(e)},
        )
    finally:
        session.close()


@router.post("/", response_model=TicketOut, status_code=status.HTTP_201_CREATED)
async def create_ticket(
    req: TicketCreateRequest,
    session: Annotated[Session, Depends(get_session)],
    background_tasks: BackgroundTasks,
):
    """Create a new support ticket and trigger the agent loop."""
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

    # Trigger agent loop in background — returns ticket immediately
    background_tasks.add_task(_run_loop_background, ticket.id)

    return ticket


@router.get("/", response_model=list[TicketOut])
def list_tickets(
    session: Annotated[Session, Depends(get_session)],
    status_filter: str | None = None,
    limit: int = 50,
):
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