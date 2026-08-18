from decimal import Decimal
from types import SimpleNamespace
import uuid

import pytest

from app.agent.loop import run_agent_loop
from app.agent.router import route_decision
from app.db.models import (
    AgentStep,
    AgentStepType,
    Escalation,
    FinalDecision,
    Policy,
    PolicyViolation,
    PromptTemplate,
    TicketStatus,
)
from app.llm.client import LLMClient, LLMResponse
from app.llm.pricing import calculate_cost
from app.policy.dsl import parse_policy_yaml
from app.policy.engine import evaluate_policy
from app.scripts.seed_policy import HELIOGRAPH_POLICY_YAML


MODEL = "gpt-4o-mini"
POLICY_ID = uuid.UUID("00000000-0000-0000-0000-000000000902")
JUDGE_POLICY_YAML = """
name: deadline_policy
version: 1
rules:
  - name: no_deadlines
    type: llm_judge
    criterion: Do not promise a delivery or resolution deadline.
    severity: block
"""


def response(content):
    tokens_in = 100
    tokens_out = 20
    return LLMResponse(
        content=content,
        model=MODEL,
        tokens_in=tokens_in,
        tokens_out=tokens_out,
        cost_usd=calculate_cost(MODEL, tokens_in, tokens_out),
        latency_ms=7,
        raw={},
    )


def install_script(monkeypatch, *entries):
    script = iter(entries)

    async def scripted_complete(self, **_kwargs):
        try:
            entry = next(script)
        except StopIteration as exc:
            raise AssertionError("Unexpected extra model call") from exc
        if isinstance(entry, Exception):
            raise entry
        return response(entry)

    monkeypatch.setattr(LLMClient, "complete", scripted_complete)


def judge_policy():
    return parse_policy_yaml(JUDGE_POLICY_YAML)


@pytest.mark.asyncio
async def test_malformed_judge_result_is_uncertain_without_fake_violation(monkeypatch):
    install_script(monkeypatch, "not-json")

    result = await evaluate_policy(judge_policy(), "We will fix it Friday.", model=MODEL)

    assert result.passed is None
    assert result.pass_rate == 0.0
    assert result.violations == []
    assert len(result.evaluation_errors) == 1
    assert "invalid response" in result.evaluation_errors[0]
    assert result.tokens_in == 100
    assert result.tokens_out == 20
    assert result.cost_usd == Decimal("0.000027")
    assert result.latency_ms == 7


@pytest.mark.asyncio
async def test_unavailable_judge_result_is_uncertain(monkeypatch):
    install_script(monkeypatch, RuntimeError("provider unavailable"))

    result = await evaluate_policy(judge_policy(), "A safe draft.", model=MODEL)

    assert result.passed is None
    assert result.pass_rate == 0.0
    assert result.violations == []
    assert "RuntimeError: provider unavailable" in result.evaluation_errors[0]
    assert (result.tokens_in, result.tokens_out, result.cost_usd) == (
        0,
        0,
        Decimal("0"),
    )


@pytest.mark.asyncio
async def test_valid_judge_pass_remains_a_confirmed_pass(monkeypatch):
    install_script(monkeypatch, '{"passes":true,"reason":"No deadline promised"}')

    result = await evaluate_policy(judge_policy(), "A safe draft.", model=MODEL)

    assert result.passed is True
    assert result.pass_rate == 1.0
    assert result.violations == []
    assert result.evaluation_errors == []


@pytest.mark.asyncio
async def test_valid_judge_block_remains_a_confirmed_violation(monkeypatch):
    install_script(monkeypatch, '{"passes":false,"reason":"Friday is a deadline"}')

    result = await evaluate_policy(
        judge_policy(), "We will fix it Friday.", model=MODEL
    )

    assert result.passed is False
    assert result.pass_rate == 0.5
    assert result.evaluation_errors == []
    assert len(result.violations) == 1
    assert result.violations[0].rule_name == "no_deadlines"
    assert result.violations[0].details["judge_reason"] == "Friday is a deadline"


@pytest.mark.asyncio
async def test_deterministic_block_still_short_circuits_judge(monkeypatch):
    async def forbidden_call(self, **_kwargs):
        raise AssertionError("LLM judge must remain skipped after a deterministic block")

    monkeypatch.setattr(LLMClient, "complete", forbidden_call)

    result = await evaluate_policy(
        parse_policy_yaml(HELIOGRAPH_POLICY_YAML),
        "We will refund $250 tomorrow.",
        model=MODEL,
    )

    assert result.passed is False
    assert result.evaluation_errors == []
    assert {violation.rule_name for violation in result.violations} >= {
        "no_guaranteed_refunds",
        "no_large_promises",
    }


@pytest.mark.asyncio
async def test_warning_only_policy_behavior_is_unchanged():
    policy = parse_policy_yaml(
        """
name: warning_only
version: 1
rules:
  - name: polite_closing
    type: require_phrases
    any_of: ["help"]
    severity: warn
"""
    )

    result = await evaluate_policy(policy, "Goodbye.", model=MODEL)

    assert result.passed is True
    assert result.pass_rate == 1.0
    assert len(result.violations) == 1
    assert result.violations[0].severity == "warn"


def test_policy_uncertainty_forces_existing_escalation_route():
    decision = route_decision(1.0, None, None, "general", "medium", "neutral")

    assert decision.action == "escalate"
    assert decision.forced is True
    assert "could not be determined" in decision.reason


class PolicyQuery:
    def __init__(self, model, policy):
        self.model = model
        self.policy = policy

    def filter_by(self, **_kwargs):
        return self

    def first(self):
        if self.model is Policy:
            return self.policy
        if self.model is PromptTemplate:
            return None
        raise AssertionError(f"Unexpected query model: {self.model}")


class RecordingSession:
    def __init__(self):
        self.added = []
        self.commit_count = 0
        self.policy = SimpleNamespace(
            id=POLICY_ID,
            name="deadline_policy",
            version=1,
            dsl_yaml=JUDGE_POLICY_YAML,
        )

    def query(self, model):
        return PolicyQuery(model, self.policy)

    def add(self, value):
        self.added.append(value)

    def flush(self):
        for value in self.added:
            if hasattr(value, "id") and value.id is None:
                value.id = uuid.uuid4()

    def commit(self):
        self.commit_count += 1

    def rows(self, model):
        return [value for value in self.added if isinstance(value, model)]


def ticket():
    return SimpleNamespace(
        id=uuid.uuid4(),
        subject="Password help",
        body="Please help me regain access.",
        customer_email="raj.mehta@example.com",
        status=TicketStatus.pending,
    )


@pytest.mark.parametrize(
    ("judge_entry", "expected_cost"),
    [
        ("not-json", Decimal("0.000108")),
        (RuntimeError("provider unavailable"), Decimal("0.000081")),
    ],
    ids=["malformed-response", "judge-unavailable"],
)
@pytest.mark.asyncio
async def test_agent_loop_escalates_and_traces_policy_uncertainty(
    monkeypatch, judge_entry, expected_cost
):
    install_script(
        monkeypatch,
        '{"category":"password_reset","urgency":"medium","sentiment":"neutral","reasoning":"Login issue"}',
        '{"action":"respond","reasoning":"Ready"}',
        "I can help restore access. Let me know if you need more help.",
        judge_entry,
    )

    async def discard_event(*_args, **_kwargs):
        return None

    monkeypatch.setattr("app.agent.loop._publish_event", discard_event)
    session = RecordingSession()
    current_ticket = ticket()

    conversation = await run_agent_loop(session, current_ticket, model=MODEL)

    assert conversation.final_decision == FinalDecision.escalated
    assert current_ticket.status == TicketStatus.escalated
    assert conversation.confidence == Decimal("0.319")
    assert conversation.total_cost_usd == expected_cost
    assert session.rows(PolicyViolation) == []
    assert len(session.rows(Escalation)) == 1
    validation = next(
        step
        for step in session.rows(AgentStep)
        if step.step_type == AgentStepType.validate
    )
    assert validation.output["passed"] is None
    assert validation.output["n_violations"] == 0
    assert validation.output["pass_rate"] == 0.0
    assert len(validation.output["evaluation_errors"]) == 1
    route = next(
        step for step in session.rows(AgentStep) if step.step_type == AgentStepType.route
    )
    assert route.input["policy_passed"] is None
    assert route.output["forced"] is True
    assert "could not be determined" in route.output["reason"]
    assert session.commit_count == 1
