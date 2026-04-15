"""
Smoke test: real LLM call + cost calculation + DB insert.
Run with:  python -m app.scripts.smoke_llm
"""
import asyncio
import uuid
from decimal import Decimal

from app.core.logging import configure_logging
from app.db.models import (
    AgentStep,
    AgentStepType,
    Conversation,
    Ticket,
    TicketChannel,
)
from app.db.session import SessionLocal
from app.llm.client import LLMClient


async def main() -> None:
    configure_logging("INFO")

    # 1. Make a real LLM call
    client = LLMClient()
    response = await client.complete(
        model="gpt-4o-mini",
        messages=[
            {"role": "system", "content": "You are a concise assistant."},
            {"role": "user", "content": "Reply with exactly: 'AgentDesk smoke test OK'."},
        ],
        max_tokens=20,
    )

    print("---- LLM response ----")
    print(f"Model:     {response.model}")
    print(f"Content:   {response.content!r}")
    print(f"Tokens in: {response.tokens_in}")
    print(f"Tokens out:{response.tokens_out}")
    print(f"Cost USD:  {response.cost_usd}")
    print(f"Latency:   {response.latency_ms}ms")

    # 2. Insert proof-of-life records into DB
    session = SessionLocal()
    try:
        ticket = Ticket(
            channel=TicketChannel.api,
            subject="[SMOKE] Phase 1 verification",
            body="This is a smoke test ticket created by app.scripts.smoke_llm.",
            customer_email="smoke-test@example.com",
        )
        session.add(ticket)
        session.flush()

        conversation = Conversation(
            ticket_id=ticket.id,
            model_primary=response.model,
            total_tokens_in=response.tokens_in,
            total_tokens_out=response.tokens_out,
            total_cost_usd=response.cost_usd,
        )
        session.add(conversation)
        session.flush()

        step = AgentStep(
            conversation_id=conversation.id,
            step_index=0,
            step_type=AgentStepType.classify,  # arbitrary, just to prove insert works
            input={"messages": [{"role": "user", "content": "smoke"}]},
            output={"content": response.content},
            model=response.model,
            tokens_in=response.tokens_in,
            tokens_out=response.tokens_out,
            cost_usd=response.cost_usd,
            latency_ms=response.latency_ms,
        )
        session.add(step)
        session.commit()

        print()
        print("---- DB insert proof ----")
        print(f"Ticket id:       {ticket.id}")
        print(f"Conversation id: {conversation.id}")
        print(f"Step id:         {step.id}")
        print(f"Step cost:       {step.cost_usd}")
        print()
        print("Phase 1 smoke test: OK")
    finally:
        session.close()


if __name__ == "__main__":
    asyncio.run(main())