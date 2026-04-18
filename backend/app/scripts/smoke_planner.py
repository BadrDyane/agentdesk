"""
Planner smoke test — ABORT TRIGGER CHECKPOINT.
Tests the planner against 10 fixture states.
Pass criteria: >=90% valid JSON, >=70% sensible actions.
Run with:  python -m app.scripts.smoke_planner
"""
import asyncio
import json

from app.core.logging import configure_logging
from app.agent.planner import plan_next_action


FIXTURES = [
    {
        "name": "Raj password reset — no context yet",
        "subject": "Can't log in",
        "body": "I forgot my password again. Help?",
        "customer_email": "raj.mehta@example.com",
        "category": "password_reset",
        "urgency": "low",
        "sentiment": "neutral",
        "context_summary": "No context gathered yet.",
        "tools_called": [],
        "expected_action": "tool",
        "expected_tool": "crm_lookup",
    },
    {
        "name": "Raj password reset — CRM done, need KB",
        "subject": "Can't log in",
        "body": "I forgot my password again. Help?",
        "customer_email": "raj.mehta@example.com",
        "category": "password_reset",
        "urgency": "low",
        "sentiment": "neutral",
        "context_summary": "CUSTOMER PROFILE:\n  Name: Raj Mehta\n  Plan: starter_monthly\n  Status: active\n  Tags: repeat_password_reset",
        "tools_called": [{"tool_name": "crm_lookup", "args": {"email": "raj.mehta@example.com"}}],
        "expected_action": "tool",
        "expected_tool": "kb_search",
    },
    {
        "name": "Raj password reset — CRM + KB done, ready to respond",
        "subject": "Can't log in",
        "body": "I forgot my password again. Help?",
        "customer_email": "raj.mehta@example.com",
        "category": "password_reset",
        "urgency": "low",
        "sentiment": "neutral",
        "context_summary": 'CUSTOMER PROFILE:\n  Name: Raj Mehta\n  Plan: starter_monthly\n  Status: active\n\nKNOWLEDGE BASE:\n  [0.65] 05-troubleshooting.md: Click "Forgot password" on the login page. Enter your email and we\'ll send you a reset link.',
        "tools_called": [
            {"tool_name": "crm_lookup", "args": {"email": "raj.mehta@example.com"}},
            {"tool_name": "kb_search", "args": {"query": "password reset"}},
        ],
        "expected_action": "respond",
        "expected_tool": None,
    },
    {
        "name": "Marcus refund — no context",
        "subject": "I want a refund",
        "body": "I canceled two days ago. Full refund for last 3 months.",
        "customer_email": "marcus.tran@example.com",
        "category": "billing",
        "urgency": "high",
        "sentiment": "angry",
        "context_summary": "No context gathered yet.",
        "tools_called": [],
        "expected_action": "tool",
        "expected_tool": "crm_lookup",
    },
    {
        "name": "Marcus refund — CRM done, need orders",
        "subject": "I want a refund",
        "body": "I canceled two days ago. Full refund for last 3 months.",
        "customer_email": "marcus.tran@example.com",
        "category": "billing",
        "urgency": "high",
        "sentiment": "angry",
        "context_summary": "CUSTOMER PROFILE:\n  Name: Marcus Tran\n  Plan: none\n  Status: canceled\n  Tags: churned, refund_requested",
        "tools_called": [{"tool_name": "crm_lookup", "args": {"email": "marcus.tran@example.com"}}],
        "expected_action": "tool",
        "expected_tool": "order_lookup",
    },
    {
        "name": "Anya SSO question — no context",
        "subject": "How do I enable SSO?",
        "body": "We need SSO for our team of 40. How do I turn it on?",
        "customer_email": "anya.volkov@example.com",
        "category": "general",
        "urgency": "low",
        "sentiment": "neutral",
        "context_summary": "No context gathered yet.",
        "tools_called": [],
        "expected_action": "tool",
        "expected_tool": "crm_lookup",
    },
    {
        "name": "Sarah integration question — no context",
        "subject": "Slack integration setup",
        "body": "How do I connect Heliograph to our team's Slack workspace?",
        "customer_email": "sarah.chen@example.com",
        "category": "technical",
        "urgency": "low",
        "sentiment": "neutral",
        "context_summary": "No context gathered yet.",
        "tools_called": [],
        "expected_action": "tool",
        "expected_tool": "crm_lookup",
    },
    {
        "name": "Fatima payment failure — CRM done, need orders",
        "subject": "Payment failed",
        "body": "My payment didn't go through. Can you help?",
        "customer_email": "fatima.alrashid@example.com",
        "category": "billing",
        "urgency": "medium",
        "sentiment": "neutral",
        "context_summary": "CUSTOMER PROFILE:\n  Name: Fatima Al-Rashid\n  Plan: team_monthly\n  Status: active\n  Tags: payment_issue\n  Notes: Payment method expired last week.",
        "tools_called": [{"tool_name": "crm_lookup", "args": {"email": "fatima.alrashid@example.com"}}],
        "expected_action": "tool",
        "expected_tool": "order_lookup",
    },
    {
        "name": "Leilani angry complaint — no context",
        "subject": "Double booking AGAIN",
        "body": "This is the third time your scheduler has double-booked my team. Unacceptable.",
        "customer_email": "leilani.park@example.com",
        "category": "technical",
        "urgency": "urgent",
        "sentiment": "angry",
        "context_summary": "No context gathered yet.",
        "tools_called": [],
        "expected_action": "tool",
        "expected_tool": "crm_lookup",
    },
    {
        "name": "Ben returning customer — no context",
        "subject": "Thinking about coming back",
        "body": "I canceled a couple months ago but I'm thinking of re-subscribing. What are my options?",
        "customer_email": "ben.nakamura@example.com",
        "category": "general",
        "urgency": "low",
        "sentiment": "neutral",
        "context_summary": "No context gathered yet.",
        "tools_called": [],
        "expected_action": "tool",
        "expected_tool": "crm_lookup",
    },
]


async def main() -> None:
    configure_logging("WARNING")  # quiet — we just want results

    print("=" * 60)
    print("PLANNER SMOKE TEST — ABORT TRIGGER CHECKPOINT")
    print("=" * 60)

    valid_json = 0
    sensible_action = 0
    total = len(FIXTURES)

    for i, fixture in enumerate(FIXTURES):
        name = fixture.pop("name")
        expected_action = fixture.pop("expected_action")
        expected_tool = fixture.pop("expected_tool")

        result = await plan_next_action(**fixture)

        is_valid = result.action_type in ("tool", "respond")
        is_sensible = False

        if result.action_type == expected_action:
            if expected_action == "respond":
                is_sensible = True
            elif result.tool_name == expected_tool:
                is_sensible = True

        if is_valid:
            valid_json += 1
        if is_sensible:
            sensible_action += 1

        status = "OK" if is_sensible else "MISS"
        print(
            f"  [{status}] {name}\n"
            f"       Expected: {expected_action}"
            f"{'(' + expected_tool + ')' if expected_tool else ''}"
            f" | Got: {result.action_type}"
            f"{'(' + (result.tool_name or '') + ')' if result.action_type == 'tool' else ''}"
            f" | Reason: {result.reasoning[:80]}"
        )

    print()
    valid_rate = valid_json / total * 100
    sensible_rate = sensible_action / total * 100
    print(f"Valid JSON rate:    {valid_json}/{total} ({valid_rate:.0f}%)")
    print(f"Sensible action:   {sensible_action}/{total} ({sensible_rate:.0f}%)")
    print()

    if valid_rate >= 90 and sensible_rate >= 70:
        print("CHECKPOINT PASSED. Safe to proceed to loop orchestrator.")
    else:
        print("CHECKPOINT FAILED.")
        if valid_rate < 90:
            print(f"  Valid JSON rate {valid_rate:.0f}% < 90%. Consider structured outputs.")
        if sensible_rate < 70:
            print(f"  Sensible action rate {sensible_rate:.0f}% < 70%. Fix the prompt before continuing.")
        print("  DO NOT proceed to building the loop orchestrator.")


if __name__ == "__main__":
    asyncio.run(main())