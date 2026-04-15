"""
Per-model pricing in USD per million tokens.
Sourced from OpenAI's published pricing as of 2025-2026.
Update when models change.
"""
from decimal import Decimal

# Prices in USD per 1M tokens (input, output)
MODEL_PRICING: dict[str, tuple[Decimal, Decimal]] = {
    "gpt-4o-mini": (Decimal("0.150"), Decimal("0.600")),
    "gpt-4o": (Decimal("2.500"), Decimal("10.000")),
    "text-embedding-3-small": (Decimal("0.020"), Decimal("0")),
}


def calculate_cost(model: str, tokens_in: int, tokens_out: int) -> Decimal:
    """Return cost in USD for a given token usage. Returns 0 if model unknown."""
    pricing = MODEL_PRICING.get(model)
    if pricing is None:
        return Decimal("0")
    price_in, price_out = pricing
    cost = (Decimal(tokens_in) * price_in + Decimal(tokens_out) * price_out) / Decimal("1000000")
    # Quantize to 6 decimal places to match Numeric(10,6) column
    return cost.quantize(Decimal("0.000001"))