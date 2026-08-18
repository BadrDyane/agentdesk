"""
Typed agent state.
Flows through the loop: classify → plan → act → observe → draft.
Immutable record of everything the agent knows at each point in the loop.
"""
from __future__ import annotations

import uuid
from dataclasses import dataclass, field
from decimal import Decimal
from typing import Any


@dataclass
class ToolCallRecord:
    """Record of a single tool invocation."""
    tool_name: str
    args: dict[str, Any]
    result: dict[str, Any]
    error: str | None = None
    latency_ms: int = 0
    cost_usd: Decimal = Decimal("0")


@dataclass
class AgentState:
    """
    Complete state of one agent conversation.
    Created at ticket intake, updated after each step.
    """
    # Identity
    conversation_id: uuid.UUID = field(default_factory=uuid.uuid4)
    ticket_id: uuid.UUID | None = None

    # Ticket content
    subject: str = ""
    body: str = ""
    customer_email: str = ""

    # Classification (set after classify step)
    category: str | None = None
    urgency: str | None = None
    sentiment: str | None = None
    classification_reasoning: str | None = None
    classifier_certainty: float = 0.0  # 0-1, derived from model confidence

    # Planner uncertainty (set when no valid tool/respond decision is available)
    planning_errors: list[str] = field(default_factory=list)

    # Context gathered by tools
    tool_calls: list[ToolCallRecord] = field(default_factory=list)
    kb_context: list[dict[str, Any]] = field(default_factory=list)  # top KB hits
    customer_profile: dict[str, Any] | None = None
    order_history: dict[str, Any] | None = None

    # Draft (set after draft step)
    draft_response: str | None = None

    # Loop control
    step_index: int = 0
    max_steps: int = 8
    max_cost_usd: Decimal = Decimal("0.10")

    # Cost tracking (accumulated across all steps)
    total_tokens_in: int = 0
    total_tokens_out: int = 0
    total_cost_usd: Decimal = Decimal("0")

    # Model info
    model_primary: str = ""

    @property
    def is_budget_exceeded(self) -> bool:
        return self.total_cost_usd >= self.max_cost_usd

    @property
    def is_max_steps_reached(self) -> bool:
        return self.step_index >= self.max_steps

    @property
    def failed_tool_calls(self) -> list[ToolCallRecord]:
        """Tool attempts that did not return a usable result."""
        return [call for call in self.tool_calls if call.error is not None]

    def add_cost(self, tokens_in: int, tokens_out: int, cost_usd: Decimal) -> None:
        """Track explicit execution cost and any associated LLM tokens."""
        self.total_tokens_in += tokens_in
        self.total_tokens_out += tokens_out
        self.total_cost_usd += cost_usd

    def get_context_summary(self) -> str:
        """
        Build a text summary of everything the agent knows so far.
        This goes into the drafter and planner prompts.
        """
        parts = []

        if self.customer_profile and self.customer_profile.get("found"):
            p = self.customer_profile
            parts.append(
                f"CUSTOMER PROFILE:\n"
                f"  Name: {p.get('name')}\n"
                f"  Email: {p.get('email')}\n"
                f"  Plan: {p.get('plan', 'none')}\n"
                f"  Seats: {p.get('seats')}\n"
                f"  Status: {p.get('status')}\n"
                f"  Tenure: {p.get('tenure_months')} months\n"
                f"  Tags: {', '.join(p.get('tags', []))}\n"
                f"  Notes: {p.get('notes', '')}"
            )

        if self.order_history and self.order_history.get("found"):
            orders = self.order_history.get("orders", [])
            if orders:
                order_lines = []
                for o in orders:
                    order_lines.append(
                        f"  - {o['order_id']}: {o['description']} "
                        f"(${o['amount_usd']}, {o['status']}, {o['date']})"
                    )
                parts.append("ORDER HISTORY:\n" + "\n".join(order_lines))

        if self.kb_context:
            kb_lines = []
            for hit in self.kb_context:
                kb_lines.append(
                    f"  [{hit.get('similarity', 0):.2f}] {hit.get('source', '?')}: "
                    f"{hit.get('text', '')[:200]}"
                )
            parts.append("KNOWLEDGE BASE:\n" + "\n".join(kb_lines))

        if not parts:
            return "No context gathered yet."

        return "\n\n".join(parts)
