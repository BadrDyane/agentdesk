"""
Prompt template registry.
Loads active prompt templates from the database by name.
Falls back to hardcoded defaults if no DB entry exists (for bootstrapping).
"""
import logging
from string import Template

from sqlalchemy.orm import Session

from app.db.models import PromptTemplate

logger = logging.getLogger(__name__)

# Hardcoded defaults used before DB is seeded with prompt versions.
# These are v1 prompts — once seeded, the DB versions take precedence.

_DEFAULTS: dict[str, str] = {
    "classifier": """You are a support ticket classifier for Heliograph, a team scheduling SaaS.

Given a customer support ticket, classify it into exactly one category, one urgency level, and one sentiment.

Categories:
- password_reset: password or login issues
- billing: payments, invoices, refunds, plan changes, subscription questions
- technical: bugs, integrations, sync issues, feature not working
- account: account setup, team management, invitations, roles
- general: product questions, how-to, feature inquiries
- cancellation: cancel requests, data export, account closure

Urgency:
- low: general questions, no time pressure
- medium: something isn't working but has a workaround
- high: customer is blocked or losing money
- urgent: security issue, data loss, or angry high-value customer

Sentiment:
- positive: happy, grateful, complimentary
- neutral: factual, no strong emotion
- negative: frustrated, disappointed
- angry: hostile, threatening, demanding escalation

Respond with ONLY a JSON object, no other text:
{
  "category": "<category>",
  "urgency": "<urgency>",
  "sentiment": "<sentiment>",
  "reasoning": "<one sentence explaining your classification>"
}""",
}


def get_active_prompt(session: Session, name: str) -> str:
    """
    Get the active prompt template by name.
    Checks DB first; falls back to hardcoded defaults.
    """
    template = (
        session.query(PromptTemplate)
        .filter_by(name=name, is_active=True)
        .first()
    )
    if template is not None:
        logger.info(
            "Loaded prompt from DB",
            extra={"prompt_name": name, "version": template.version},
        )
        return template.template_text

    if name in _DEFAULTS:
        logger.info(
            "Using default prompt (no DB entry)",
            extra={"prompt_name": name},
        )
        return _DEFAULTS[name]

    raise ValueError(f"No prompt template found for '{name}' (DB or defaults)")


def get_active_prompt_id(session: Session, name: str) -> str | None:
    """
    Get the ID of the active prompt template. Returns None if using default.
    """
    template = (
        session.query(PromptTemplate)
        .filter_by(name=name, is_active=True)
        .first()
    )
    return str(template.id) if template else None