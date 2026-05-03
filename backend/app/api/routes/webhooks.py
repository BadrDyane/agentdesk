"""
Webhook intake endpoint.
Accepts tickets from external systems (email forwarding, Zapier, etc.)
with HMAC signature verification for security.
"""
import hashlib
import hmac
import logging
import uuid
from typing import Annotated

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, Header, Request
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.config import settings
from app.db.models import Ticket, TicketChannel
from app.db.session import get_session, SessionLocal

router = APIRouter(prefix="/api/webhooks", tags=["webhooks"])
logger = logging.getLogger(__name__)


class WebhookTicketPayload(BaseModel):
    subject: str
    body: str
    customer_email: str
    external_id: str | None = None


def _verify_hmac(payload_bytes: bytes, signature: str, secret: str) -> bool:
    """Verify HMAC-SHA256 signature."""
    expected = hmac.new(
        secret.encode("utf-8"),
        payload_bytes,
        hashlib.sha256,
    ).hexdigest()
    return hmac.compare_digest(expected, signature)


async def _run_loop_background(ticket_id: uuid.UUID) -> None:
    """Run agent loop in background with its own session."""
    from app.agent.loop import run_agent_loop

    session = SessionLocal()
    try:
        ticket = session.get(Ticket, ticket_id)
        if ticket:
            await run_agent_loop(session, ticket)
    except Exception as e:
        logger.error("Webhook loop failed", extra={"ticket_id": str(ticket_id), "error": str(e)})
    finally:
        session.close()


@router.post("/intake")
async def webhook_intake(
    request: Request,
    background_tasks: BackgroundTasks,
    session: Annotated[Session, Depends(get_session)],
    x_webhook_signature: Annotated[str | None, Header()] = None,
):
    """
    Receive a ticket from an external system via webhook.

    Security: requires HMAC-SHA256 signature in X-Webhook-Signature header.
    The signature is computed as: HMAC-SHA256(secret, request_body).hexdigest()

    Idempotency: if external_id is provided and a ticket with the same
    (channel, external_id) already exists, returns 200 (not 201) without
    creating a duplicate.
    """
    # Read raw body for signature verification
    body_bytes = await request.body()

    # Verify signature
    if not x_webhook_signature:
        raise HTTPException(401, "Missing X-Webhook-Signature header")

    if not _verify_hmac(body_bytes, x_webhook_signature, settings.webhook_hmac_secret):
        logger.warning("Webhook signature verification failed")
        raise HTTPException(403, "Invalid signature")

    # Parse payload
    try:
        import json
        data = json.loads(body_bytes)
        payload = WebhookTicketPayload(**data)
    except Exception as e:
        raise HTTPException(400, f"Invalid payload: {e}")

    # Idempotency check
    if payload.external_id:
        existing = (
            session.query(Ticket)
            .filter_by(channel=TicketChannel.webhook, external_id=payload.external_id)
            .first()
        )
        if existing:
            logger.info(
                "Duplicate webhook ignored",
                extra={"external_id": payload.external_id},
            )
            return {"status": "duplicate", "ticket_id": str(existing.id)}

    # Create ticket
    ticket = Ticket(
        channel=TicketChannel.webhook,
        subject=payload.subject,
        body=payload.body,
        customer_email=payload.customer_email,
        external_id=payload.external_id,
    )
    session.add(ticket)
    session.commit()
    session.refresh(ticket)

    # Trigger agent loop
    background_tasks.add_task(_run_loop_background, ticket.id)

    logger.info(
        "Webhook ticket created",
        extra={
            "ticket_id": str(ticket.id),
            "external_id": payload.external_id,
            "customer_email": payload.customer_email,
        },
    )

    return {"status": "created", "ticket_id": str(ticket.id)}