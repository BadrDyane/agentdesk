"""
Event bus for real-time streaming.
Abstract interface with in-process asyncio implementation.
Redis implementation is a drop-in replacement for multi-worker deployments.
"""
from __future__ import annotations

import asyncio
import logging
import uuid
from abc import ABC, abstractmethod
from typing import Any, AsyncIterator

logger = logging.getLogger(__name__)


class EventBus(ABC):
    """Abstract event bus interface. Redis version implements the same methods."""

    @abstractmethod
    async def publish(self, channel: str, event: dict[str, Any]) -> None:
        """Publish an event to a channel."""
        ...

    @abstractmethod
    async def subscribe(self, channel: str) -> tuple[str, AsyncIterator[dict[str, Any]]]:
        """
        Subscribe to a channel. Returns (subscriber_id, async_iterator).
        The iterator yields events as they arrive.
        """
        ...

    @abstractmethod
    async def unsubscribe(self, channel: str, subscriber_id: str) -> None:
        """Remove a subscriber from a channel."""
        ...


class InProcessEventBus(EventBus):
    """
    In-process event bus using asyncio.Queue per subscriber.
    Works for single-worker deployments (which is all of v1).
    """

    def __init__(self) -> None:
        # channel -> {subscriber_id: asyncio.Queue}
        self._channels: dict[str, dict[str, asyncio.Queue]] = {}

    async def publish(self, channel: str, event: dict[str, Any]) -> None:
        subscribers = self._channels.get(channel, {})
        for sub_id, queue in subscribers.items():
            try:
                queue.put_nowait(event)
            except asyncio.QueueFull:
                logger.warning(
                    "Queue full, dropping event",
                    extra={"channel": channel, "subscriber": sub_id},
                )

    async def subscribe(self, channel: str) -> tuple[str, AsyncIterator[dict[str, Any]]]:
        sub_id = str(uuid.uuid4())
        if channel not in self._channels:
            self._channels[channel] = {}
        queue: asyncio.Queue = asyncio.Queue(maxsize=100)
        self._channels[channel][sub_id] = queue

        async def _iterator() -> AsyncIterator[dict[str, Any]]:
            try:
                while True:
                    event = await queue.get()
                    yield event
            except asyncio.CancelledError:
                return

        logger.info(
            "Subscriber added",
            extra={"channel": channel, "subscriber_id": sub_id},
        )
        return sub_id, _iterator()

    async def unsubscribe(self, channel: str, subscriber_id: str) -> None:
        subs = self._channels.get(channel, {})
        if subscriber_id in subs:
            del subs[subscriber_id]
            if not subs:
                del self._channels[channel]
            logger.info(
                "Subscriber removed",
                extra={"channel": channel, "subscriber_id": subscriber_id},
            )


# Singleton — imported by the agent loop and SSE endpoints
event_bus = InProcessEventBus()