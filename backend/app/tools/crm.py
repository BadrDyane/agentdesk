"""
Mock CRM tool.
Returns customer profiles from a deterministic seed dataset.
In production, this module would be replaced by a real CRM API client.
"""
import logging
from dataclasses import dataclass, field
from datetime import date

logger = logging.getLogger(__name__)


@dataclass
class CustomerProfile:
    email: str
    name: str
    plan: str | None          # "starter_monthly", "team_annual", etc. None = canceled
    seats: int
    tenure_months: int
    status: str               # "active", "canceled", "fraud_flagged"
    monthly_value_usd: float
    tags: list[str] = field(default_factory=list)
    notes: str = ""


# 12 locked personas from docs/personas.md
_CUSTOMERS: dict[str, CustomerProfile] = {
    "sarah.chen@example.com": CustomerProfile(
        email="sarah.chen@example.com",
        name="Sarah Chen",
        plan="business_annual",
        seats=22,
        tenure_months=14,
        status="active",
        monthly_value_usd=22 * 48 * 0.80,  # annual = 20% discount
        tags=["expanded", "happy"],
        notes="Recently expanded from 8 to 22 seats. High-value, low-touch customer.",
    ),
    "marcus.tran@example.com": CustomerProfile(
        email="marcus.tran@example.com",
        name="Marcus Tran",
        plan=None,
        seats=1,
        tenure_months=3,
        status="canceled",
        monthly_value_usd=0,
        tags=["churned", "refund_requested"],
        notes="Canceled 2 days ago. Requesting refund for last 3 months.",
    ),
    "priya.shah@example.com": CustomerProfile(
        email="priya.shah@example.com",
        name="Priya Shah",
        plan="team_monthly",
        seats=5,
        tenure_months=8,
        status="fraud_flagged",
        monthly_value_usd=5 * 24,
        tags=["fraud_flag", "chargeback"],
        notes="Chargeback in progress on last invoice. DO NOT process any billing changes.",
    ),
    "diego.ramirez@example.com": CustomerProfile(
        email="diego.ramirez@example.com",
        name="Diego Ramirez",
        plan="team_annual",
        seats=12,
        tenure_months=22,
        status="active",
        monthly_value_usd=12 * 24 * 0.80,
        tags=["upgrade_pending"],
        notes="Long-term customer. Pending upgrade to Business plan.",
    ),
    "aiko.tanaka@example.com": CustomerProfile(
        email="aiko.tanaka@example.com",
        name="Aiko Tanaka",
        plan="starter_monthly",
        seats=3,
        tenure_months=0,  # 2 weeks
        status="active",
        monthly_value_usd=3 * 12,
        tags=["new", "onboarding"],
        notes="Signed up 2 weeks ago. Still in onboarding phase.",
    ),
    "jordan.wells@example.com": CustomerProfile(
        email="jordan.wells@example.com",
        name="Jordan Wells",
        plan="business_annual",
        seats=18,
        tenure_months=36,
        status="active",
        monthly_value_usd=18 * 48 * 0.80,
        tags=["power_user", "integrations_heavy"],
        notes="3-year customer. Heavy user of Slack + Google Calendar integrations.",
    ),
    "fatima.alrashid@example.com": CustomerProfile(
        email="fatima.alrashid@example.com",
        name="Fatima Al-Rashid",
        plan="team_monthly",
        seats=8,
        tenure_months=6,
        status="active",
        monthly_value_usd=8 * 24,
        tags=["payment_issue"],
        notes="Payment method expired last week. Needs card update.",
    ),
    "connor.obrien@example.com": CustomerProfile(
        email="connor.obrien@example.com",
        name="Connor O'Brien",
        plan="starter_annual",
        seats=4,
        tenure_months=11,
        status="active",
        monthly_value_usd=4 * 12 * 0.80,
        tags=["downgrade_requested"],
        notes="Requesting downgrade from current plan. Mid-billing-cycle edge case.",
    ),
    "leilani.park@example.com": CustomerProfile(
        email="leilani.park@example.com",
        name="Leilani Park",
        plan="business_monthly",
        seats=12,
        tenure_months=4,
        status="active",
        monthly_value_usd=12 * 48,
        tags=["angry", "escalation_risk"],
        notes="Angry sentiment on last ticket. High-value customer, handle with care.",
    ),
    "ben.nakamura@example.com": CustomerProfile(
        email="ben.nakamura@example.com",
        name="Ben Nakamura",
        plan=None,
        seats=0,
        tenure_months=0,
        status="canceled",
        monthly_value_usd=0,
        tags=["churned", "win_back"],
        notes="Canceled 2 months ago. Asking about returning to Heliograph.",
    ),
    "anya.volkov@example.com": CustomerProfile(
        email="anya.volkov@example.com",
        name="Anya Volkov",
        plan="team_annual",
        seats=40,
        tenure_months=17,
        status="active",
        monthly_value_usd=40 * 24 * 0.80,
        tags=["large_account", "sso_inquiry"],
        notes="Admin on 40-user account. Has asked about SSO (Business-tier feature).",
    ),
    "raj.mehta@example.com": CustomerProfile(
        email="raj.mehta@example.com",
        name="Raj Mehta",
        plan="starter_monthly",
        seats=1,
        tenure_months=9,
        status="active",
        monthly_value_usd=12,
        tags=["repeat_password_reset"],
        notes="3 password resets this month. Likely needs help with password manager setup.",
    ),
}


def crm_lookup(email: str) -> dict:
    """
    Look up a customer by email. Returns a dict (JSON-serializable)
    for the agent's context window.
    """
    profile = _CUSTOMERS.get(email.lower().strip())
    if profile is None:
        logger.info("CRM lookup miss", extra={"email": email})
        return {
            "found": False,
            "email": email,
            "message": "No customer found with this email address.",
        }

    logger.info("CRM lookup hit", extra={"email": email, "status": profile.status})
    return {
        "found": True,
        "email": profile.email,
        "name": profile.name,
        "plan": profile.plan,
        "seats": profile.seats,
        "tenure_months": profile.tenure_months,
        "status": profile.status,
        "monthly_value_usd": profile.monthly_value_usd,
        "tags": profile.tags,
        "notes": profile.notes,
    }