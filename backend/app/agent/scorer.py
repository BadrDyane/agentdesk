"""
Confidence scorer.
Computes a composite confidence score from three components:
  - Classifier certainty (0.20 weight)
  - Retrieval relevance (0.40 weight)
  - Validation pass rate (0.40 weight)
Plus a per-category multiplier for adaptive thresholds.
"""
import logging
from dataclasses import dataclass

logger = logging.getLogger(__name__)

# Per-category confidence multipliers.
# >1.0 = we're more confident in this category (lower effective threshold).
# <1.0 = we're less confident (higher effective threshold).
CATEGORY_MULTIPLIERS: dict[str, float] = {
    "password_reset": 1.10,   # high confidence — simple, well-documented
    "general": 1.05,          # usually safe to auto-resolve
    "account": 1.00,          # neutral
    "technical": 0.95,        # slightly harder, might need human
    "billing": 0.85,          # money involved, be careful
    "cancellation": 0.80,     # retention risk, prefer human review
}


@dataclass
class ConfidenceBreakdown:
    classifier: float         # 0-1
    retrieval: float          # 0-1
    validation: float         # 0-1
    category_multiplier: float
    raw_score: float          # before multiplier
    final_score: float        # after multiplier, clamped 0-1


def compute_confidence(
    classifier_certainty: float,
    retrieval_scores: list[float],
    validation_pass_rate: float,
    category: str,
) -> ConfidenceBreakdown:
    """
    Compute composite confidence from three components.

    classifier_certainty: 0-1, how certain the classifier was.
    retrieval_scores: list of similarity scores from KB search hits.
    validation_pass_rate: 0-1, fraction of policy rules passed.
    category: ticket category (for per-category multiplier).
    """
    # Normalize retrieval: mean of top-3 similarity scores, or 0 if no hits
    if retrieval_scores:
        top_scores = sorted(retrieval_scores, reverse=True)[:3]
        retrieval = sum(top_scores) / len(top_scores)
        # Normalize: similarity scores are typically 0.1-0.7 for good matches.
        # Scale so 0.5+ maps to high confidence.
        retrieval = min(1.0, retrieval * 2.0)
    else:
        retrieval = 0.3  # no KB search = moderate uncertainty, not zero

    # Weights
    raw_score = (
        0.20 * classifier_certainty
        + 0.40 * retrieval
        + 0.40 * validation_pass_rate
    )

    # Category multiplier
    multiplier = CATEGORY_MULTIPLIERS.get(category, 1.0)

    # Apply multiplier — this adjusts the effective threshold per category
    final_score = raw_score * multiplier

    # Clamp to [0, 1]
    final_score = max(0.0, min(1.0, final_score))

    breakdown = ConfidenceBreakdown(
        classifier=round(classifier_certainty, 3),
        retrieval=round(retrieval, 3),
        validation=round(validation_pass_rate, 3),
        category_multiplier=round(multiplier, 3),
        raw_score=round(raw_score, 3),
        final_score=round(final_score, 3),
    )

    logger.info(
        "Confidence scored",
        extra={
            "classifier": breakdown.classifier,
            "retrieval": breakdown.retrieval,
            "validation": breakdown.validation,
            "multiplier": breakdown.category_multiplier,
            "raw": breakdown.raw_score,
            "final": breakdown.final_score,
        },
    )

    return breakdown