"""
Draft validator.
Runs the draft through the active policy and returns the result.
"""
import logging
from typing import Any

from sqlalchemy.orm import Session

from app.db.models import Policy
from app.policy.dsl import parse_policy_yaml
from app.policy.engine import PolicyResult, evaluate_policy

logger = logging.getLogger(__name__)


async def validate_draft(
    session: Session,
    draft_text: str,
    ticket_context: dict[str, Any] | None = None,
    model: str | None = None,
) -> tuple[PolicyResult | None, str | None]:
    """
    Validate a draft against the active policy.
    Returns (PolicyResult, policy_id) or (None, None) if no active policy.
    """
    # Find active policy
    active_policy = (
        session.query(Policy)
        .filter_by(is_active=True)
        .first()
    )

    if active_policy is None:
        logger.info("No active policy found, skipping validation")
        return None, None

    policy_def = parse_policy_yaml(active_policy.dsl_yaml)

    result = await evaluate_policy(
        policy=policy_def,
        draft_text=draft_text,
        ticket_context=ticket_context,
        model=model,
    )

    logger.info(
        "Validation complete",
        extra={
            "policy_name": active_policy.name,
            "policy_version": active_policy.version,
            "passed": result.passed,
            "n_violations": len(result.violations),
            "n_evaluation_errors": len(result.evaluation_errors),
        },
    )

    return result, str(active_policy.id)
