"""
Ticket classifier.
Single LLM call that categorizes a ticket into {category, urgency, sentiment}.
This is the first component of the agent loop — it runs before planning.
"""
import json
import logging
from dataclasses import dataclass
from decimal import Decimal

from sqlalchemy.orm import Session

from app.config import settings
from app.llm.client import LLMClient
from app.prompts.registry import get_active_prompt

logger = logging.getLogger(__name__)


@dataclass
class ClassificationResult:
    category: str
    urgency: str
    sentiment: str
    reasoning: str
    tokens_in: int
    tokens_out: int
    cost_usd: Decimal
    latency_ms: int
    model: str


VALID_CATEGORIES = {
    "password_reset", "billing", "technical",
    "account", "general", "cancellation",
}
VALID_URGENCY = {"low", "medium", "high", "urgent"}
VALID_SENTIMENT = {"positive", "neutral", "negative", "angry"}


async def classify_ticket(
    session: Session,
    subject: str,
    body: str,
    customer_email: str,
    model: str | None = None,
) -> ClassificationResult:
    """
    Classify a ticket using a single LLM call.
    Returns a typed ClassificationResult with cost tracked.
    """
    model = model or settings.model_primary
    system_prompt = get_active_prompt(session, "classifier")

    user_message = (
        f"Customer email: {customer_email}\n"
        f"Subject: {subject}\n"
        f"Body: {body}"
    )

    llm = LLMClient()
    response = await llm.complete(
        model=model,
        messages=[
            {"role": "system", "content": system_prompt},
            {"role": "user", "content": user_message},
        ],
        response_format={"type": "json_object"},
        max_tokens=200,
    )

    # Parse and validate
    try:
        parsed = json.loads(response.content)
    except json.JSONDecodeError as e:
        logger.error("Classifier returned invalid JSON", extra={"content": response.content[:300]})
        raise ValueError(f"Classifier returned invalid JSON: {e}")

    category = parsed.get("category", "general")
    urgency = parsed.get("urgency", "medium")
    sentiment = parsed.get("sentiment", "neutral")
    reasoning = parsed.get("reasoning", "")

    # Clamp to valid values
    if category not in VALID_CATEGORIES:
        logger.warning("Invalid category, defaulting", extra={"raw": category})
        category = "general"
    if urgency not in VALID_URGENCY:
        logger.warning("Invalid urgency, defaulting", extra={"raw": urgency})
        urgency = "medium"
    if sentiment not in VALID_SENTIMENT:
        logger.warning("Invalid sentiment, defaulting", extra={"raw": sentiment})
        sentiment = "neutral"

    result = ClassificationResult(
        category=category,
        urgency=urgency,
        sentiment=sentiment,
        reasoning=reasoning,
        tokens_in=response.tokens_in,
        tokens_out=response.tokens_out,
        cost_usd=response.cost_usd,
        latency_ms=response.latency_ms,
        model=response.model,
    )

    logger.info(
        "Ticket classified",
        extra={
            "category": result.category,
            "urgency": result.urgency,
            "sentiment": result.sentiment,
            "cost_usd": str(result.cost_usd),
        },
    )

    return result