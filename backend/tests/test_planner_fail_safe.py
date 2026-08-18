from decimal import Decimal
from types import SimpleNamespace
import json
import uuid

import pytest

from app.agent.loop import run_agent_loop
from app.agent.planner import plan_next_action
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
    ToolCall,
)
from app.llm.client import LLMClient, LLMResponse
from app.llm.pricing import calculate_cost


MODEL = "gpt-4o-mini"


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


async def call_planner(monkeypatch, entry):
    install_script(monkeypatch, entry)
    return await plan_next_action(
        subject="Password help",
        body="Please help me regain access.",
        customer_email="raj.mehta@example.com",
        category="password_reset",
        urgency="medium",
        sentiment="neutral",
        context_summary="No context gathered yet.",
        tools_called=[],
        model=MODEL,
    )


@pytest.mark.asyncio
async def test_valid_respond_remains_a_deliberate_decision(monkeypatch):
    action = await call_planner(
        monkeypatch,
        '{"action":"respond","reasoning":"Enough context"}',
    )

    assert action.action_type == "respond"
    assert action.reasoning == "Enough context"
    assert action.planning_error is None
    assert action.cost_usd == Decimal("0.000027")


@pytest.mark.asyncio
async def test_valid_tool_remains_a_deliberate_decision(monkeypatch):
    action = await call_planner(
        monkeypatch,
        '{"action":"tool","tool_name":"crm_lookup","tool_args":{"email":"raj.mehta@example.com"},"reasoning":"Need profile"}',
    )

    assert action.action_type == "tool"
    assert action.tool_name == "crm_lookup"
    assert action.tool_args == {"email": "raj.mehta@example.com"}
    assert action.planning_error is None


@pytest.mark.parametrize(
    "payload",
    [
        [],
        {},
        {"action": "send"},
        {"action": "tool", "tool_args": {}},
        {"action": "tool", "tool_name": "crm_lookup"},
    ],
    ids=[
        "non-object",
        "missing-action",
        "unknown-action",
        "missing-tool-name",
        "missing-tool-args",
    ],
)
@pytest.mark.asyncio
async def test_structurally_invalid_plans_are_uncertain(monkeypatch, payload):
    action = await call_planner(monkeypatch, json.dumps(payload))

    assert action.action_type == "uncertain"
    assert action.planning_error is not None
    assert action.tool_name is None
    assert action.cost_usd == Decimal("0.000027")
    assert (action.tokens_in, action.tokens_out, action.latency_ms) == (100, 20, 7)


@pytest.mark.asyncio
async def test_provider_exception_is_uncertain_without_response_usage(monkeypatch):
    action = await call_planner(monkeypatch, RuntimeError("provider unavailable"))

    assert action.action_type == "uncertain"
    assert "RuntimeError: provider unavailable" in action.planning_error
    assert action.model == MODEL
    assert (action.tokens_in, action.tokens_out, action.cost_usd, action.latency_ms) == (
        0,
        0,
        Decimal("0"),
        0,
    )


@pytest.mark.parametrize(
    ("policy_passed", "tool_failures", "reason_fragment"),
    [
        (False, [], "failed policy validation"),
        (None, [], "could not be determined"),
        (True, ["crm_lookup"], "Planning could not produce"),
    ],
)
def test_existing_safety_priorities_remain_truthful(
    policy_passed, tool_failures, reason_fragment
):
    decision = route_decision(
        1.0,
        None,
        policy_passed,
        "general",
        "medium",
        "neutral",
        planning_errors=["invalid plan"],
        tool_failures=tool_failures,
    )

    assert decision.action == "escalate"
    assert decision.forced is True
    assert reason_fragment in decision.reason


def test_low_confidence_without_safety_failures_is_unchanged():
    decision = route_decision(
        0.5,
        None,
        True,
        "general",
        "medium",
        "neutral",
        planning_errors=[],
        tool_failures=[],
    )

    assert decision.action == "escalate"
    assert decision.forced is False
    assert "< threshold" in decision.reason


class EmptyQuery:
    def __init__(self, model):
        self.model = model

    def filter_by(self, **_kwargs):
        return self

    def first(self):
        if self.model in {Policy, PromptTemplate}:
            return None
        raise AssertionError(f"Unexpected query model: {self.model}")


class RecordingSession:
    def __init__(self):
        self.added = []
        self.commit_count = 0

    def query(self, model):
        return EmptyQuery(model)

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
    ("planner_entry", "expected_cost"),
    [
        ("not-json", Decimal("0.000081")),
        (RuntimeError("provider unavailable"), Decimal("0.000054")),
    ],
    ids=["malformed-response", "provider-exception"],
)
@pytest.mark.asyncio
async def test_planner_uncertainty_blocks_high_confidence_auto_resolution(
    monkeypatch, planner_entry, expected_cost
):
    install_script(
        monkeypatch,
        '{"category":"password_reset","urgency":"medium","sentiment":"neutral","reasoning":"Login issue"}',
        planner_entry,
        "I can help restore access. Let me know if you need more help.",
    )

    async def discard_event(*_args, **_kwargs):
        return None

    monkeypatch.setattr("app.agent.loop._publish_event", discard_event)
    session = RecordingSession()
    current_ticket = ticket()

    conversation = await run_agent_loop(session, current_ticket, model=MODEL)

    assert conversation.confidence == Decimal("0.759")
    assert conversation.total_cost_usd == expected_cost
    assert conversation.final_decision == FinalDecision.escalated
    assert current_ticket.status == TicketStatus.escalated
    assert session.rows(ToolCall) == []
    assert session.rows(PolicyViolation) == []
    assert len(session.rows(Escalation)) == 1
    plan = next(
        step for step in session.rows(AgentStep) if step.step_type == AgentStepType.plan
    )
    assert plan.output["action_type"] == "uncertain"
    assert plan.output["planning_error"]
    route = next(
        step for step in session.rows(AgentStep) if step.step_type == AgentStepType.route
    )
    assert route.input["policy_passed"] is True
    assert route.input["planning_errors"] == [plan.output["planning_error"]]
    assert route.input["tool_failures"] == []
    assert route.output["forced"] is True
    assert "Planning could not produce a valid decision" in route.output["reason"]
    assert session.rows(Escalation)[0].reasoning_summary == route.output["reason"]
    assert session.commit_count == 1
