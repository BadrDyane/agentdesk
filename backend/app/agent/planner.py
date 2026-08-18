"""
Agent planner.
Single LLM call that decides the next action: call a tool or draft a response.
Outputs structured JSON with the action type and parameters.
"""
import json
import logging
from dataclasses import dataclass
from decimal import Decimal
from typing import Any

from app.config import settings
from app.llm.client import LLMClient
from app.tools.registry import get_tools_description

logger = logging.getLogger(__name__)


@dataclass
class PlannerAction:
    """The planner's decision for the next step."""
    action_type: str   # "tool", "respond", or "uncertain"
    tool_name: str | None = None
    tool_args: dict[str, Any] | None = None
    reasoning: str = ""
    planning_error: str | None = None
    tokens_in: int = 0
    tokens_out: int = 0
    cost_usd: Decimal = Decimal("0")
    latency_ms: int = 0
    model: str = ""


PLANNER_SYSTEM_PROMPT = """You are the planning component of an AI customer support agent for Heliograph, a team scheduling SaaS.

Your job is to decide the NEXT SINGLE ACTION to take to help resolve a customer ticket.

## Current ticket
Subject: {subject}
Body: {body}
Customer email: {customer_email}

## Classification
Category: {category}
Urgency: {urgency}
Sentiment: {sentiment}

## Context gathered so far
{context_summary}

## Tools already called
{tools_called}

## {tools_description}

## Rules
1. ALWAYS look up the customer profile (crm_lookup) before anything else, unless already done.
2. For billing questions, ALWAYS check order history (order_lookup) before responding.
3. Use kb_search for product questions, how-to, troubleshooting, policies.
4. Do NOT call the same tool with the same arguments twice.
5. When you have enough context to answer the ticket, choose "respond".
6. Keep it efficient — most tickets need 2-3 tool calls at most.

## Response format
Respond with ONLY a JSON object, no other text:

To call a tool:
{{"action": "tool", "tool_name": "<name>", "tool_args": {{"<param>": "<value>"}}, "reasoning": "<why this tool>"}}

To draft a response (when you have enough context):
{{"action": "respond", "reasoning": "<why you're ready to respond>"}}
"""


async def plan_next_action(
    subject: str,
    body: str,
    customer_email: str,
    category: str,
    urgency: str,
    sentiment: str,
    context_summary: str,
    tools_called: list[dict[str, Any]],
    model: str | None = None,
) -> PlannerAction:
    """
    Decide the next action for the agent loop.
    Returns a PlannerAction with either a tool call or a respond signal.
    """
    model = model or settings.model_primary

    # Format tools already called
    if tools_called:
        called_lines = []
        for tc in tools_called:
            called_lines.append(f"- {tc['tool_name']}({tc['args']})")
        tools_called_str = "\n".join(called_lines)
    else:
        tools_called_str = "None yet."

    system_prompt = PLANNER_SYSTEM_PROMPT.format(
        subject=subject,
        body=body,
        customer_email=customer_email,
        category=category,
        urgency=urgency,
        sentiment=sentiment,
        context_summary=context_summary,
        tools_called=tools_called_str,
        tools_description=get_tools_description(),
    )

    llm = LLMClient()
    try:
        response = await llm.complete(
            model=model,
            messages=[
                {"role": "system", "content": system_prompt},
                {"role": "user", "content": "What is the next action?"},
            ],
            response_format={"type": "json_object"},
            max_tokens=200,
        )
    except Exception as exc:
        error = f"Planner unavailable: {type(exc).__name__}: {exc}"
        logger.error("Planner unavailable", extra={"error": str(exc), "model": model})
        return PlannerAction(
            action_type="uncertain",
            reasoning="Planner could not produce a decision.",
            planning_error=error,
            model=model,
        )

    # Parse
    try:
        parsed = json.loads(response.content)
        if not isinstance(parsed, dict):
            raise ValueError("response must be a JSON object")
    except (json.JSONDecodeError, TypeError, ValueError) as exc:
        logger.error(
            "Planner returned invalid JSON",
            extra={"content": str(response.content)[:300]},
        )
        return PlannerAction(
            action_type="uncertain",
            reasoning="Planner response could not be parsed or validated.",
            planning_error=f"Planner response invalid: {exc}",
            tokens_in=response.tokens_in,
            tokens_out=response.tokens_out,
            cost_usd=response.cost_usd,
            latency_ms=response.latency_ms,
            model=response.model,
        )

    action = parsed.get("action")
    reasoning = parsed.get("reasoning", "")

    if action == "tool":
        tool_name = parsed.get("tool_name")
        tool_args = parsed.get("tool_args")
        if not isinstance(tool_name, str) or not tool_name.strip():
            error = "Planner tool action requires a non-empty tool_name."
        elif not isinstance(tool_args, dict):
            error = "Planner tool action requires tool_args to be an object."
        else:
            error = None

        if error is not None:
            logger.error("Planner returned invalid tool action", extra={"error": error})
            return PlannerAction(
                action_type="uncertain",
                reasoning="Planner returned an incomplete tool decision.",
                planning_error=error,
                tokens_in=response.tokens_in,
                tokens_out=response.tokens_out,
                cost_usd=response.cost_usd,
                latency_ms=response.latency_ms,
                model=response.model,
            )

        logger.info(
            "Planner chose tool",
            extra={
                "tool": tool_name,
                "reasoning": reasoning,
                "cost_usd": str(response.cost_usd),
            },
        )

        return PlannerAction(
            action_type="tool",
            tool_name=tool_name,
            tool_args=tool_args,
            reasoning=reasoning,
            tokens_in=response.tokens_in,
            tokens_out=response.tokens_out,
            cost_usd=response.cost_usd,
            latency_ms=response.latency_ms,
            model=response.model,
        )
    elif action == "respond":
        logger.info(
            "Planner chose respond",
            extra={
                "reasoning": reasoning,
                "cost_usd": str(response.cost_usd),
            },
        )

        return PlannerAction(
            action_type="respond",
            reasoning=reasoning,
            tokens_in=response.tokens_in,
            tokens_out=response.tokens_out,
            cost_usd=response.cost_usd,
            latency_ms=response.latency_ms,
            model=response.model,
        )

    error = "Planner response requires action 'tool' or 'respond'."
    logger.error("Planner returned invalid action", extra={"action": action})
    return PlannerAction(
        action_type="uncertain",
        reasoning="Planner returned an unknown or missing action.",
        planning_error=error,
        tokens_in=response.tokens_in,
        tokens_out=response.tokens_out,
        cost_usd=response.cost_usd,
        latency_ms=response.latency_ms,
        model=response.model,
    )
