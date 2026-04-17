"""
Phase 3 smoke test.
Tests: ticket creation, CRM lookup, order lookup, classifier.
Run with:  python -m app.scripts.smoke_phase3
"""
import asyncio
import json

from app.core.logging import configure_logging
from app.db.models import AgentStep, AgentStepType, Conversation, Ticket, TicketChannel
from app.db.session import SessionLocal
from app.tools.crm import crm_lookup
from app.tools.orders import order_lookup
from app.tools.registry import execute_tool, get_tools_description
from app.agent.classifier import classify_ticket


async def main() -> None:
    configure_logging("INFO")

    print("=" * 60)
    print("PHASE 3 SMOKE TEST")
    print("=" * 60)

    # 1. Test CRM lookup
    print("\n--- CRM Lookup: Sarah Chen ---")
    result = crm_lookup("sarah.chen@example.com")
    print(json.dumps(result, indent=2))
    assert result["found"] is True
    assert result["status"] == "active"

    print("\n--- CRM Lookup: Unknown ---")
    result = crm_lookup("nobody@example.com")
    print(json.dumps(result, indent=2))
    assert result["found"] is False

    # 2. Test Order lookup
    print("\n--- Order Lookup: Priya Shah ---")
    result = order_lookup("priya.shah@example.com")
    print(json.dumps(result, indent=2))
    assert result["found"] is True
    assert result["orders"][0]["status"] == "chargeback"

    # 3. Test tool registry dispatch
    print("\n--- Tool Registry: crm_lookup via dispatch ---")
    tool_result = await execute_tool("crm_lookup", {"email": "raj.mehta@example.com"})
    print(f"Tool: {tool_result.tool_name}, Latency: {tool_result.latency_ms}ms")
    print(json.dumps(tool_result.result, indent=2))
    assert tool_result.error is None
    assert tool_result.result["found"] is True

    print("\n--- Tool Registry: unknown tool ---")
    tool_result = await execute_tool("nonexistent_tool", {"foo": "bar"})
    print(f"Error: {tool_result.error}")
    assert tool_result.error == "Unknown tool: nonexistent_tool"

    print("\n--- Tools description (for planner prompt) ---")
    print(get_tools_description())

    # 4. Test classifier with real LLM call
    print("\n--- Classifier: Raj password reset ---")
    session = SessionLocal()
    try:
        # Create a test ticket
        ticket = Ticket(
            channel=TicketChannel.api,
            subject="Can't log in again",
            body="Hi, I forgot my password again. This is the third time this month. Can you help me reset it?",
            customer_email="raj.mehta@example.com",
        )
        session.add(ticket)
        session.flush()

        # Classify it
        classification = await classify_ticket(
            session=session,
            subject=ticket.subject,
            body=ticket.body,
            customer_email=ticket.customer_email,
        )
        print(f"Category:  {classification.category}")
        print(f"Urgency:   {classification.urgency}")
        print(f"Sentiment: {classification.sentiment}")
        print(f"Reasoning: {classification.reasoning}")
        print(f"Cost:      ${classification.cost_usd}")
        print(f"Latency:   {classification.latency_ms}ms")

        assert classification.category == "password_reset", f"Expected password_reset, got {classification.category}"

        # Persist as an agent step to prove DB works
        conversation = Conversation(
            ticket_id=ticket.id,
            model_primary=classification.model,
            total_tokens_in=classification.tokens_in,
            total_tokens_out=classification.tokens_out,
            total_cost_usd=classification.cost_usd,
        )
        session.add(conversation)
        session.flush()

        step = AgentStep(
            conversation_id=conversation.id,
            step_index=0,
            step_type=AgentStepType.classify,
            input={"subject": ticket.subject, "body": ticket.body},
            output={
                "category": classification.category,
                "urgency": classification.urgency,
                "sentiment": classification.sentiment,
                "reasoning": classification.reasoning,
            },
            model=classification.model,
            tokens_in=classification.tokens_in,
            tokens_out=classification.tokens_out,
            cost_usd=classification.cost_usd,
            latency_ms=classification.latency_ms,
        )
        session.add(step)
        session.commit()

        print(f"\nPersisted: ticket={ticket.id}, conversation={conversation.id}, step={step.id}")

    finally:
        session.close()

    # 5. Test classifier with a billing ticket
    print("\n--- Classifier: Marcus refund request ---")
    session = SessionLocal()
    try:
        classification = await classify_ticket(
            session=session,
            subject="I want a refund",
            body="I canceled two days ago and I want a full refund for my last three months. This is unacceptable.",
            customer_email="marcus.tran@example.com",
        )
        print(f"Category:  {classification.category}")
        print(f"Urgency:   {classification.urgency}")
        print(f"Sentiment: {classification.sentiment}")
        print(f"Reasoning: {classification.reasoning}")

        assert classification.category in ("billing", "cancellation"), f"Expected billing/cancellation, got {classification.category}"
    finally:
        session.close()

    print("\n" + "=" * 60)
    print("PHASE 3 SMOKE TEST: ALL PASSED")
    print("=" * 60)


if __name__ == "__main__":
    asyncio.run(main())