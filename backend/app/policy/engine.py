"""
Policy engine.
Evaluates a draft response against a set of policy rules.
Deterministic rules run first (zero cost). LLM judge runs last (if needed).
"""
import json
import logging
import re
from dataclasses import dataclass, field
from decimal import Decimal
from typing import Any

from app.config import settings
from app.llm.client import LLMClient
from app.policy.dsl import PolicyDefinition, PolicyRule, RuleType

logger = logging.getLogger(__name__)


@dataclass
class ViolationRecord:
    rule_name: str
    rule_type: str
    severity: str
    details: dict[str, Any]


@dataclass
class PolicyResult:
    passed: bool | None  # True=pass, False=violation, None=evaluation uncertainty
    violations: list[ViolationRecord] = field(default_factory=list)
    evaluation_errors: list[str] = field(default_factory=list)
    tokens_in: int = 0
    tokens_out: int = 0
    cost_usd: Decimal = Decimal("0")
    latency_ms: int = 0

    @property
    def pass_rate(self) -> float:
        """Fraction of rules that passed (0.0 to 1.0)."""
        if self.passed is None:
            return 0.0
        if not self.violations:
            return 1.0
        block_count = sum(1 for v in self.violations if v.severity == "block")
        # If no blocks, it's a pass with warnings
        if block_count == 0:
            return 1.0
        # Otherwise, rough fraction
        total_checked = len(self.violations) + 1  # +1 because we don't track passes
        return max(0.0, 1.0 - (block_count / total_checked))


async def evaluate_policy(
    policy: PolicyDefinition,
    draft_text: str,
    ticket_context: dict[str, Any] | None = None,
    model: str | None = None,
) -> PolicyResult:
    """
    Evaluate a draft response against all rules in a policy.
    Deterministic rules first, LLM judge last (only if deterministic pass).
    """
    violations: list[ViolationRecord] = []
    evaluation_errors: list[str] = []
    total_tokens_in = 0
    total_tokens_out = 0
    total_cost = Decimal("0")
    total_latency = 0

    # Run deterministic rules first
    for rule in policy.rules:
        if rule.rule_type == RuleType.llm_judge:
            continue  # deferred

        result = _evaluate_deterministic_rule(rule, draft_text, ticket_context)
        if result is not None:
            violations.append(result)

    # Check if any block violations already — skip expensive LLM judge
    has_blocks = any(v.severity == "block" for v in violations)

    # Run LLM judge rules only if deterministic rules passed
    if not has_blocks:
        for rule in policy.rules:
            if rule.rule_type != RuleType.llm_judge:
                continue

            result, error, tokens_in, tokens_out, cost, latency = await _evaluate_llm_judge(
                rule,
                draft_text,
                ticket_context,
                model or settings.model_primary,
            )
            total_tokens_in += tokens_in
            total_tokens_out += tokens_out
            total_cost += cost
            total_latency += latency

            if result is not None:
                violations.append(result)
            if error is not None:
                evaluation_errors.append(error)

    has_blocks = any(v.severity == "block" for v in violations)

    if evaluation_errors:
        logger.warning(
            "Policy evaluation completed with uncertainty",
            extra={
                "n_violations": len(violations),
                "n_evaluation_errors": len(evaluation_errors),
                "has_blocks": has_blocks,
                "cost_usd": str(total_cost),
            },
        )
    elif violations:
        logger.info(
            "Policy evaluation completed with violations",
            extra={
                "n_violations": len(violations),
                "has_blocks": has_blocks,
                "cost_usd": str(total_cost),
            },
        )
    else:
        logger.info("Policy evaluation passed", extra={"cost_usd": str(total_cost)})

    if has_blocks:
        passed = False
    elif evaluation_errors:
        passed = None
    else:
        passed = True

    return PolicyResult(
        passed=passed,
        violations=violations,
        evaluation_errors=evaluation_errors,
        tokens_in=total_tokens_in,
        tokens_out=total_tokens_out,
        cost_usd=total_cost,
        latency_ms=total_latency,
    )


def _evaluate_deterministic_rule(
    rule: PolicyRule,
    draft_text: str,
    ticket_context: dict[str, Any] | None,
) -> ViolationRecord | None:
    """Evaluate a single deterministic rule. Returns None if passed."""
    draft_lower = draft_text.lower()

    if rule.rule_type == RuleType.forbid_phrases:
        phrases = rule.config.get("phrases", [])
        for phrase in phrases:
            if phrase.lower() in draft_lower:
                return ViolationRecord(
                    rule_name=rule.name,
                    rule_type=rule.rule_type.value,
                    severity=rule.severity.value,
                    details={"forbidden_phrase": phrase, "found_in": "draft"},
                )

    elif rule.rule_type == RuleType.require_phrases:
        any_of = rule.config.get("any_of", [])
        if any_of and not any(p.lower() in draft_lower for p in any_of):
            return ViolationRecord(
                rule_name=rule.name,
                rule_type=rule.rule_type.value,
                severity=rule.severity.value,
                details={"required_any_of": any_of, "none_found": True},
            )

    elif rule.rule_type == RuleType.max_response_length:
        max_chars = rule.config.get("max_chars", 1500)
        if len(draft_text) > max_chars:
            return ViolationRecord(
                rule_name=rule.name,
                rule_type=rule.rule_type.value,
                severity=rule.severity.value,
                details={"max_chars": max_chars, "actual_chars": len(draft_text)},
            )

    elif rule.rule_type == RuleType.forbid_promises_above:
        pattern = rule.config.get("pattern", r"\$(\d+)")
        max_value = rule.config.get("max_value", 100)
        matches = re.findall(pattern, draft_text)
        for match in matches:
            try:
                value = float(match)
                if value > max_value:
                    return ViolationRecord(
                        rule_name=rule.name,
                        rule_type=rule.rule_type.value,
                        severity=rule.severity.value,
                        details={
                            "pattern": pattern,
                            "max_value": max_value,
                            "found_value": value,
                        },
                    )
            except ValueError:
                continue

    return None


async def _evaluate_llm_judge(
    rule: PolicyRule,
    draft_text: str,
    ticket_context: dict[str, Any] | None,
    model: str,
) -> tuple[ViolationRecord | None, str | None, int, int, Decimal, int]:
    """
    Evaluate using an LLM judge. Returns violation/error plus usage metadata.
    """
    criterion = rule.config.get("criterion", "")
    if not criterion:
        return None, f"Policy judge '{rule.name}' has no criterion.", 0, 0, Decimal("0"), 0

    system_prompt = f"""You are a policy compliance checker for a customer support system.

Evaluate whether the following support response violates this policy:

POLICY: {criterion}

Respond with ONLY a JSON object:
{{"passes": true/false, "reason": "brief explanation"}}
"""

    llm = LLMClient()
    try:
        response = await llm.complete(
            model=model,
            messages=[
                {"role": "system", "content": system_prompt},
                {"role": "user", "content": f"Support response to evaluate:\n\n{draft_text}"},
            ],
            response_format={"type": "json_object"},
            max_tokens=100,
        )
    except Exception as exc:
        error = f"Policy judge '{rule.name}' unavailable: {type(exc).__name__}: {exc}"
        logger.error("Policy judge unavailable", extra={"rule": rule.name, "error": str(exc)})
        return None, error, 0, 0, Decimal("0"), 0

    try:
        parsed = json.loads(response.content)
        if not isinstance(parsed, dict) or not isinstance(parsed.get("passes"), bool):
            raise ValueError("response must contain a boolean 'passes' field")
        passes = parsed["passes"]
        reason = parsed.get("reason", "")
    except (json.JSONDecodeError, TypeError, ValueError) as exc:
        error = f"Policy judge '{rule.name}' returned an invalid response: {exc}"
        logger.error("Policy judge response invalid", extra={"rule": rule.name, "error": str(exc)})
        return (
            None,
            error,
            response.tokens_in,
            response.tokens_out,
            response.cost_usd,
            response.latency_ms,
        )

    violation = None
    if not passes:
        violation = ViolationRecord(
            rule_name=rule.name,
            rule_type=rule.rule_type.value,
            severity=rule.severity.value,
            details={"criterion": criterion, "judge_reason": reason},
        )

    return (
        violation,
        None,
        response.tokens_in,
        response.tokens_out,
        response.cost_usd,
        response.latency_ms,
    )
