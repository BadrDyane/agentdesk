from decimal import Decimal
from types import SimpleNamespace
import uuid

import pytest

from app.agent.loop import run_agent_loop
from app.agent.router import route_decision
from app.agent.state import AgentState, ToolCallRecord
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
from app.tools import registry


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


def install_script(monkeypatch, *contents):
    script = iter(contents)

    async def scripted_complete(self, **_kwargs):
        try:
            return response(next(script))
        except StopIteration as exc:
            raise AssertionError("Unexpected extra model call") from exc

    monkeypatch.setattr(LLMClient, "complete", scripted_complete)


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


async def run_tool_scenario(monkeypatch, tool_name):
    install_script(
        monkeypatch,
        '{"category":"password_reset","urgency":"medium","sentiment":"neutral","reasoning":"Login issue"}',
        f'{{"action":"tool","tool_name":"{tool_name}","tool_args":{{"email":"raj.mehta@example.com"}},"reasoning":"Need account context"}}',
        '{"action":"respond","reasoning":"Continue after tool attempt"}',
        "I can help restore access. Let me know if you need more help.",
    )

    async def discard_event(*_args, **_kwargs):
        return None

    monkeypatch.setattr("app.agent.loop._publish_event", discard_event)
    session = RecordingSession()
    current_ticket = ticket()
    conversation = await run_agent_loop(session, current_ticket, model=MODEL)
    return session, current_ticket, conversation


def test_agent_state_retains_failed_and_successful_tool_attempts():
    state = AgentState(
        tool_calls=[
            ToolCallRecord("crm_lookup", {"email": "x"}, {}, "timeout"),
            ToolCallRecord("kb_search", {"query": "reset"}, {"hits": []}),
        ]
    )

    assert [call.tool_name for call in state.failed_tool_calls] == ["crm_lookup"]


def test_high_confidence_cannot_override_tool_failure():
    decision = route_decision(
        0.99,
        None,
        True,
        "password_reset",
        "medium",
        "neutral",
        tool_failures=["crm_lookup"],
    )

    assert decision.action == "escalate"
    assert decision.forced is True
    assert "Tool execution failed (crm_lookup)" in decision.reason


@pytest.mark.parametrize(
    ("policy_passed", "reason_fragment"),
    [(False, "failed policy validation"), (None, "could not be determined")],
)
def test_policy_routing_keeps_priority_over_tool_failure(
    policy_passed, reason_fragment
):
    decision = route_decision(
        1.0,
        None,
        policy_passed,
        "general",
        "medium",
        "neutral",
        tool_failures=["kb_search"],
    )

    assert decision.action == "escalate"
    assert reason_fragment in decision.reason
    assert "Tool execution failed" not in decision.reason


def test_low_confidence_without_tool_failure_keeps_confidence_route():
    decision = route_decision(
        0.5,
        None,
        True,
        "general",
        "medium",
        "neutral",
        tool_failures=[],
    )

    assert decision.action == "escalate"
    assert decision.forced is False
    assert "< threshold" in decision.reason


@pytest.mark.asyncio
async def test_unknown_tool_failure_blocks_otherwise_autonomous_resolution(monkeypatch):
    session, current_ticket, conversation = await run_tool_scenario(
        monkeypatch, "missing_tool"
    )

    assert conversation.confidence == Decimal("0.759")
    assert conversation.final_decision == FinalDecision.escalated
    assert current_ticket.status == TicketStatus.escalated
    tool_call = session.rows(ToolCall)[0]
    assert tool_call.error == "Unknown tool: missing_tool"
    assert tool_call.result == {}
    assert session.rows(PolicyViolation) == []
    route = next(
        step for step in session.rows(AgentStep) if step.step_type == AgentStepType.route
    )
    assert route.input["policy_passed"] is True
    assert route.input["tool_failures"] == [
        {"tool_name": "missing_tool", "error": "Unknown tool: missing_tool"}
    ]
    assert route.output["forced"] is True
    assert "Tool execution failed (missing_tool)" in route.output["reason"]
    escalation = session.rows(Escalation)[0]
    assert escalation.reasoning_summary == route.output["reason"]


@pytest.mark.asyncio
async def test_tool_exception_normalization_blocks_autonomous_resolution(monkeypatch):
    async def failing_crm(**_kwargs):
        raise RuntimeError("deterministic CRM outage")

    monkeypatch.setitem(registry._DISPATCH, "crm_lookup", failing_crm)
    session, _, conversation = await run_tool_scenario(monkeypatch, "crm_lookup")

    assert conversation.confidence == Decimal("0.759")
    assert conversation.final_decision == FinalDecision.escalated
    assert session.rows(ToolCall)[0].error == "deterministic CRM outage"
    route = next(
        step for step in session.rows(AgentStep) if step.step_type == AgentStepType.route
    )
    assert route.output["forced"] is True
    assert "Tool execution failed (crm_lookup)" in route.output["reason"]


@pytest.mark.asyncio
async def test_later_success_does_not_claim_unrepresentable_recovery(monkeypatch):
    install_script(
        monkeypatch,
        '{"category":"general","urgency":"medium","sentiment":"neutral","reasoning":"Product question"}',
        '{"action":"tool","tool_name":"missing_tool","tool_args":{},"reasoning":"First dependency"}',
        '{"action":"tool","tool_name":"kb_search","tool_args":{"query":"reset"},"reasoning":"Try documentation"}',
        '{"action":"respond","reasoning":"Documentation found"}',
        "Reset links expire after fifteen minutes. Let me know if you need help.",
    )

    async def successful_kb(query):
        assert query == "reset"
        return {
            "hits": [
                {
                    "chunk_id": "chunk-7",
                    "source": "security.md",
                    "chunk_index": 3,
                    "text": "Reset links expire after fifteen minutes.",
                    "similarity": 0.82,
                }
            ]
        }

    async def discard_event(*_args, **_kwargs):
        return None

    monkeypatch.setitem(registry._DISPATCH, "kb_search", successful_kb)
    monkeypatch.setattr("app.agent.loop._publish_event", discard_event)
    session = RecordingSession()

    conversation = await run_agent_loop(session, ticket(), model=MODEL)

    assert conversation.confidence == Decimal("1.0")
    assert conversation.final_decision == FinalDecision.escalated
    assert [call.error for call in session.rows(ToolCall)] == [
        "Unknown tool: missing_tool",
        None,
    ]
    route = next(
        step for step in session.rows(AgentStep) if step.step_type == AgentStepType.route
    )
    assert route.input["tool_failures"] == [
        {"tool_name": "missing_tool", "error": "Unknown tool: missing_tool"}
    ]
