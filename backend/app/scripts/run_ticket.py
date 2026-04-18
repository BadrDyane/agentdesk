"""
Run the agent loop on a ticket by ID.
Usage:  python -m app.scripts.run_ticket <ticket-id>
"""
import asyncio
import sys
import uuid

from app.core.logging import configure_logging
from app.db.session import SessionLocal
from app.db.models import Ticket
from app.agent.loop import run_agent_loop


async def main() -> None:
    configure_logging("INFO")

    if len(sys.argv) < 2:
        print("Usage: python -m app.scripts.run_ticket <ticket-id>")
        sys.exit(1)

    ticket_id = uuid.UUID(sys.argv[1])
    session = SessionLocal()

    try:
        ticket = session.get(Ticket, ticket_id)
        if not ticket:
            print(f"Ticket not found: {ticket_id}")
            sys.exit(1)

        print(f"Running agent loop for ticket {ticket_id}...")
        conv = await run_agent_loop(session, ticket)

        print(f"\n{'=' * 60}")
        print(f"Conversation:  {conv.id}")
        print(f"Status:        {conv.status.value}")
        print(f"Decision:      {conv.final_decision}")
        print(f"Total cost:    ${conv.total_cost_usd}")
        print(f"Total tokens:  {conv.total_tokens_in} in / {conv.total_tokens_out} out")
        print(f"Latency:       {conv.latency_ms}ms")
        print(f"{'=' * 60}")
    finally:
        session.close()


if __name__ == "__main__":
    asyncio.run(main())