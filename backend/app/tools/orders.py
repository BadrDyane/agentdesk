"""
Mock order/billing tool.
Returns billing records from a deterministic seed dataset.
In production, this would query Stripe or an internal billing system.
"""
import logging
from dataclasses import dataclass
from datetime import date

logger = logging.getLogger(__name__)


@dataclass
class OrderRecord:
    order_id: str
    email: str
    date: str           # ISO format
    description: str
    amount_usd: float
    status: str          # "paid", "failed", "refund_pending", "chargeback", "canceled"
    plan: str


# 10 locked orders from docs/personas.md
_ORDERS: list[OrderRecord] = [
    OrderRecord(
        order_id="ORD-001",
        email="sarah.chen@example.com",
        date="2026-04-01",
        description="Business Annual - 22 seats (monthly invoice)",
        amount_usd=22 * 48 * 0.80,
        status="paid",
        plan="business_annual",
    ),
    OrderRecord(
        order_id="ORD-002",
        email="marcus.tran@example.com",
        date="2026-04-10",
        description="Starter Monthly - 1 seat (final invoice, cancellation)",
        amount_usd=12,
        status="canceled",
        plan="starter_monthly",
    ),
    OrderRecord(
        order_id="ORD-003",
        email="priya.shah@example.com",
        date="2026-03-28",
        description="Team Monthly - 5 seats",
        amount_usd=5 * 24,
        status="chargeback",
        plan="team_monthly",
    ),
    OrderRecord(
        order_id="ORD-004",
        email="diego.ramirez@example.com",
        date="2026-04-05",
        description="Team Annual - 12 seats (upgrade to Business pending)",
        amount_usd=12 * 24 * 0.80,
        status="paid",
        plan="team_annual",
    ),
    OrderRecord(
        order_id="ORD-005",
        email="aiko.tanaka@example.com",
        date="2026-04-02",
        description="Starter Monthly - 3 seats (first invoice)",
        amount_usd=3 * 12,
        status="paid",
        plan="starter_monthly",
    ),
    OrderRecord(
        order_id="ORD-006",
        email="jordan.wells@example.com",
        date="2026-04-01",
        description="Business Annual - 18 seats (monthly invoice)",
        amount_usd=18 * 48 * 0.80,
        status="paid",
        plan="business_annual",
    ),
    OrderRecord(
        order_id="ORD-007",
        email="fatima.alrashid@example.com",
        date="2026-04-08",
        description="Team Monthly - 8 seats (PAYMENT FAILED - expired card)",
        amount_usd=8 * 24,
        status="failed",
        plan="team_monthly",
    ),
    OrderRecord(
        order_id="ORD-008",
        email="connor.obrien@example.com",
        date="2026-04-01",
        description="Starter Annual - 4 seats (downgrade request pending)",
        amount_usd=4 * 12 * 0.80,
        status="paid",
        plan="starter_annual",
    ),
    OrderRecord(
        order_id="ORD-009",
        email="leilani.park@example.com",
        date="2026-04-01",
        description="Business Monthly - 12 seats",
        amount_usd=12 * 48,
        status="paid",
        plan="business_monthly",
    ),
    OrderRecord(
        order_id="ORD-010",
        email="raj.mehta@example.com",
        date="2026-04-01",
        description="Starter Monthly - 1 seat",
        amount_usd=12,
        status="paid",
        plan="starter_monthly",
    ),
]


def order_lookup(email: str) -> dict:
    """
    Look up billing records by customer email. Returns a dict
    (JSON-serializable) for the agent's context window.
    """
    email_clean = email.lower().strip()
    matches = [o for o in _ORDERS if o.email == email_clean]

    if not matches:
        logger.info("Order lookup miss", extra={"email": email})
        return {
            "found": False,
            "email": email,
            "orders": [],
            "message": "No billing records found for this email.",
        }

    logger.info("Order lookup hit", extra={"email": email, "n_orders": len(matches)})
    return {
        "found": True,
        "email": email_clean,
        "orders": [
            {
                "order_id": o.order_id,
                "date": o.date,
                "description": o.description,
                "amount_usd": o.amount_usd,
                "status": o.status,
                "plan": o.plan,
            }
            for o in matches
        ],
    }