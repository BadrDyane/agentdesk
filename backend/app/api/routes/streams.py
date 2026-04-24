"""SSE streaming endpoints for real-time dashboard updates."""
import asyncio
import json
import logging
from typing import Any

from fastapi import APIRouter
from fastapi.responses import StreamingResponse

from app.streaming.bus import event_bus

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/api/streams", tags=["streams"])

HEARTBEAT_INTERVAL = 15  # seconds


async def _sse_generator(channel: str):
    """Generate SSE events from an event bus channel."""
    sub_id, iterator = await event_bus.subscribe(channel)
    try:
        while True:
            try:
                # Wait for event with timeout (for heartbeat)
                event = await asyncio.wait_for(
                    iterator.__anext__(),
                    timeout=HEARTBEAT_INTERVAL,
                )
                data = json.dumps(event, default=str)
                yield f"event: {event.get('type', 'message')}\ndata: {data}\n\n"
            except asyncio.TimeoutError:
                # Send heartbeat comment to keep connection alive
                yield ": heartbeat\n\n"
            except StopAsyncIteration:
                break
    finally:
        await event_bus.unsubscribe(channel, sub_id)


@router.get("/dashboard")
async def stream_dashboard():
    """
    Global dashboard stream. Receives all events:
    ticket_created, conversation_started, step_completed,
    conversation_completed, escalation_created.
    """
    return StreamingResponse(
        _sse_generator("dashboard"),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "X-Accel-Buffering": "no",
            "Connection": "keep-alive",
        },
    )


@router.get("/conversations/{conversation_id}")
async def stream_conversation(conversation_id: str):
    """Per-conversation stream. Receives steps as they complete."""
    return StreamingResponse(
        _sse_generator(f"conversation:{conversation_id}"),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "X-Accel-Buffering": "no",
            "Connection": "keep-alive",
        },
    )