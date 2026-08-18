"""
Decision router.
Decides autonomous_send vs escalate based on confidence threshold,
CRM flags, and policy violations.
"""
import logging
from dataclasses import dataclass
from typing import Any

from app.config import settings

logger = logging.getLogger(__name__)


@dataclass
class RoutingDecision:
    action: str             # "autonomous_send" or "escalate"
    reason: str             # human-readable explanation
    confidence: float
    threshold: float
    forced: bool = False    # True if escalated due to hard rule, not confidence


def route_decision(
    confidence: float,
    customer_profile: dict[str, Any] | None,
    policy_passed: bool | None,
    category: str,
    urgency: str,
    sentiment: str,
    planning_errors: list[str] | None = None,
    tool_failures: list[str] | None = None,
) -> RoutingDecision:
    """
    Decide whether to send autonomously or escalate.
    Hard rules override confidence scoring.
    """
    threshold = settings.default_confidence_threshold

    # --- Hard escalation rules (override everything) ---

    # 1. Fraud-flagged customers ALWAYS escalate
    if customer_profile and customer_profile.get("status") == "fraud_flagged":
        logger.info("Routing: forced escalate (fraud flag)")
        return RoutingDecision(
            action="escalate",
            reason="Customer account is fraud-flagged. All tickets must be reviewed by a human.",
            confidence=confidence,
            threshold=threshold,
            forced=True,
        )

    # 2. Policy evaluation uncertainty → escalate
    if policy_passed is None:
        logger.info("Routing: forced escalate (policy uncertainty)")
        return RoutingDecision(
            action="escalate",
            reason="Policy compliance could not be determined. Requires human review.",
            confidence=confidence,
            threshold=threshold,
            forced=True,
        )

    # 3. Policy violation with block severity → escalate
    if policy_passed is False:
        logger.info("Routing: forced escalate (policy violation)")
        return RoutingDecision(
            action="escalate",
            reason="Draft response failed policy validation. Requires human review.",
            confidence=confidence,
            threshold=threshold,
            forced=True,
        )

    # 4. Planner uncertainty means no valid decision was produced
    if planning_errors:
        logger.info(
            "Routing: forced escalate (planner uncertainty)",
            extra={"n_planning_errors": len(planning_errors)},
        )
        return RoutingDecision(
            action="escalate",
            reason="Planning could not produce a valid decision. Requires human review.",
            confidence=confidence,
            threshold=threshold,
            forced=True,
        )

    # 5. A failed planned tool leaves required context/evidence uncertain
    if tool_failures:
        failed_names = ", ".join(dict.fromkeys(tool_failures))
        logger.info(
            "Routing: forced escalate (tool failure)",
            extra={"failed_tools": tool_failures},
        )
        return RoutingDecision(
            action="escalate",
            reason=(
                f"Tool execution failed ({failed_names}); required context or evidence "
                "may be unavailable. Requires human review."
            ),
            confidence=confidence,
            threshold=threshold,
            forced=True,
        )

    # 6. Angry + urgent → escalate (human touch needed)
    if sentiment == "angry" and urgency == "urgent":
        logger.info("Routing: forced escalate (angry + urgent)")
        return RoutingDecision(
            action="escalate",
            reason="Customer is angry and the issue is urgent. Human empathy required.",
            confidence=confidence,
            threshold=threshold,
            forced=True,
        )

    # --- Confidence-based routing ---

    if confidence >= threshold:
        logger.info(
            "Routing: autonomous send",
            extra={"confidence": confidence, "threshold": threshold},
        )
        return RoutingDecision(
            action="autonomous_send",
            reason=f"Confidence {confidence:.3f} >= threshold {threshold}. Safe to send.",
            confidence=confidence,
            threshold=threshold,
        )
    else:
        logger.info(
            "Routing: escalate (low confidence)",
            extra={"confidence": confidence, "threshold": threshold},
        )
        return RoutingDecision(
            action="escalate",
            reason=f"Confidence {confidence:.3f} < threshold {threshold}. Needs human review.",
            confidence=confidence,
            threshold=threshold,
        )
