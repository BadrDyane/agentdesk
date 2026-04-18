"""
Response drafter.
Takes the agent's gathered context and produces a customer-facing reply.
Single LLM call with all context in the prompt.
"""
import logging
from dataclasses import dataclass
from decimal import Decimal

from app.config import settings
from app.llm.client import LLMClient

logger = logging.getLogger(__name__)


@dataclass
class DraftResult:
    response_text: str
    tokens_in: int
    tokens_out: int
    cost_usd: Decimal
    latency_ms: int
    model: str


DRAFTER_SYSTEM_PROMPT = """You are a customer support agent for Heliograph, a team scheduling SaaS.

Write a helpful, professional, and concise reply to the customer's support ticket.

## Rules
1. Be warm but professional. Use the customer's first name.
2. Answer their question directly — don't ask them to repeat information they already gave.
3. If the knowledge base provided relevant documentation, use it. Cite specific steps.
4. If the customer has a billing issue, reference their specific account details.
5. If you don't have enough information to fully resolve, say so honestly.
6. Do NOT make promises about refunds, credits, or compensation without policy backing.
7. Do NOT mention internal tools, CRM, or agent systems — the customer doesn't know about those.
8. Keep responses under 200 words unless the question requires detailed steps.
9. End with a clear next step or offer of further help.

## Ticket
Subject: {subject}
Body: {body}
Customer email: {customer_email}

## Classification
Category: {category} | Urgency: {urgency} | Sentiment: {sentiment}

## Context
{context_summary}

Write your reply now. Output ONLY the reply text — no subject line, no greeting prefix like "Dear", just the response body starting with the customer's first name.
"""


async def draft_response(
    subject: str,
    body: str,
    customer_email: str,
    category: str,
    urgency: str,
    sentiment: str,
    context_summary: str,
    model: str | None = None,
) -> DraftResult:
    """Generate a customer-facing response based on gathered context."""
    model = model or settings.model_primary

    system_prompt = DRAFTER_SYSTEM_PROMPT.format(
        subject=subject,
        body=body,
        customer_email=customer_email,
        category=category,
        urgency=urgency,
        sentiment=sentiment,
        context_summary=context_summary,
    )

    llm = LLMClient()
    response = await llm.complete(
        model=model,
        messages=[
            {"role": "system", "content": system_prompt},
            {"role": "user", "content": "Write the support reply."},
        ],
        max_tokens=500,
    )

    logger.info(
        "Draft generated",
        extra={
            "response_len": len(response.content),
            "cost_usd": str(response.cost_usd),
        },
    )

    return DraftResult(
        response_text=response.content,
        tokens_in=response.tokens_in,
        tokens_out=response.tokens_out,
        cost_usd=response.cost_usd,
        latency_ms=response.latency_ms,
        model=response.model,
    )