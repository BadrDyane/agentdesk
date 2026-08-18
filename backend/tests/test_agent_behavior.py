import json
from decimal import Decimal
from types import SimpleNamespace
import uuid

import pytest

from app.agent.classifier import classify_ticket
from app.agent.loop import run_agent_loop
from app.agent.planner import plan_next_action
from app.agent.router import route_decision
from app.agent.scorer import compute_confidence
from app.agent.state import AgentState
from app.db.models import (
    AgentStep,
    AgentStepType,
    Conversation,
    ConversationStatus,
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
from app.policy.dsl import parse_policy_yaml
from app.policy.engine import evaluate_policy
from app.scripts.seed_policy import HELIOGRAPH_POLICY_YAML
from app.tools import registry


MODEL = "gpt-4o-mini"
POLICY_ID = uuid.UUID("00000000-0000-0000-0000-000000000901")
BLOCKING_POLICY_YAML = """
name: behavior_test_policy
version: 1
rules:
  - name: no_guaranteed_refunds
    type: forbid_phrases
    phrases: ["we will refund"]
    severity: block
"""


class BehaviorQuery:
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


class BehaviorSession:
    def __init__(self, policy=None):
        self.policy = policy
        self.added = []
        self.commit_count = 0

    def query(self, model):
        return BehaviorQuery(model, self.policy)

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


def make_ticket(email="raj.mehta@example.com"):
    return SimpleNamespace(
        id=uuid.uuid4(),
        subject="I cannot sign in",
        body="Please help me regain access.",
        customer_email=email,
        status=TicketStatus.pending,
    )


def llm_response(content, *, tokens_in=100, tokens_out=20):
    return LLMResponse(
        content=content,
        model=MODEL,
        tokens_in=tokens_in,
        tokens_out=tokens_out,
        cost_usd=calculate_cost(MODEL, tokens_in, tokens_out),
        latency_ms=7,
        raw={},
    )


def install_llm_script(monkeypatch, *contents):
    responses = iter([llm_response(content) for content in contents])
    calls = []

    async def scripted_complete(self, **kwargs):
        calls.append(kwargs)
        try:
            return next(responses)
        except StopIteration as exc:
            raise AssertionError("Unexpected extra model call") from exc

    monkeypatch.setattr(LLMClient, "complete", scripted_complete)
    return calls


def install_event_recorder(monkeypatch):
    events = []

    async def record_event(conversation_id, event_type, data):
        events.append({"conversation_id": conversation_id, "type": event_type, **data})

    monkeypatch.setattr("app.agent.loop._publish_event", record_event)
    return events


def active_policy():
    return SimpleNamespace(
        id=POLICY_ID,
        name="behavior_test_policy",
        version=1,
        dsl_yaml=BLOCKING_POLICY_YAML,
    )


@pytest.mark.asyncio
async def test_classifier_clamps_unknown_labels_and_preserves_usage(monkeypatch):
    install_llm_script(
        monkeypatch,
        json.dumps(
            {
                "category": "security",
                "urgency": "immediate",
                "sentiment": "confused",
                "reasoning": "Unrecognized labels exercise the boundary.",
            }
        ),
    )

    result = await classify_ticket(
        BehaviorSession(), "Subject", "Body", "person@example.com", model=MODEL
    )

    assert (result.category, result.urgency, result.sentiment) == (
        "general",
        "medium",
        "neutral",
    )
    assert (result.tokens_in, result.tokens_out, result.cost_usd) == (
        100,
        20,
        Decimal("0.000027"),
    )


@pytest.mark.asyncio
async def test_planner_malformed_json_is_fail_safe_uncertainty(monkeypatch):
    install_llm_script(monkeypatch, "not-json")

    action = await plan_next_action(
        subject="Subject",
        body="Body",
        customer_email="person@example.com",
        category="general",
        urgency="medium",
        sentiment="neutral",
        context_summary="No context gathered yet.",
        tools_called=[],
        model=MODEL,
    )

    assert action.action_type == "uncertain"
    assert action.tool_name is None
    assert "could not be parsed" in action.reasoning
    assert action.planning_error is not None
    assert action.cost_usd == Decimal("0.000027")


@pytest.mark.asyncio
async def test_planner_valid_tool_plan_preserves_name_arguments_and_usage(monkeypatch):
    install_llm_script(
        monkeypatch,
        '{"action":"tool","tool_name":"order_lookup","tool_args":{"email":"buyer@example.com"},"reasoning":"Billing requires orders"}',
    )

    action = await plan_next_action(
        subject="Invoice",
        body="Why was I charged?",
        customer_email="buyer@example.com",
        category="billing",
        urgency="medium",
        sentiment="neutral",
        context_summary="No context gathered yet.",
        tools_called=[],
        model=MODEL,
    )

    assert action.action_type == "tool"
    assert action.tool_name == "order_lookup"
    assert action.tool_args == {"email": "buyer@example.com"}
    assert action.model == MODEL


@pytest.mark.asyncio
async def test_unknown_tool_returns_a_persistable_error_result():
    result = await registry.execute_tool("missing_tool", {"value": 1})

    assert result.tool_name == "missing_tool"
    assert result.args == {"value": 1}
    assert result.result == {}
    assert result.error == "Unknown tool: missing_tool"


@pytest.mark.asyncio
async def test_tool_exception_is_normalized_instead_of_escaping(monkeypatch):
    async def failing_tool(**_kwargs):
        raise RuntimeError("deterministic adapter failure")

    monkeypatch.setitem(registry._DISPATCH, "crm_lookup", failing_tool)
    result = await registry.execute_tool("crm_lookup", {"email": "x@example.com"})

    assert result.result == {}
    assert result.error == "deterministic adapter failure"


def test_context_summary_keeps_retrieval_source_text_and_similarity():
    state = AgentState(
        kb_context=[
            {
                "chunk_id": "chunk-7",
                "source": "security.md",
                "text": "Reset links expire after fifteen minutes.",
                "similarity": 0.82,
            }
        ]
    )

    summary = state.get_context_summary()

    assert "KNOWLEDGE BASE" in summary
    assert "[0.82] security.md" in summary
    assert "Reset links expire after fifteen minutes." in summary


def test_no_retrieval_evidence_has_explicit_moderate_uncertainty_score():
    result = compute_confidence(0.85, [], 1.0, "general")

    assert result.retrieval == 0.3
    assert result.raw_score == 0.69
    assert result.final_score == 0.725


def test_retrieval_score_uses_only_the_three_strongest_hits():
    result = compute_confidence(0.85, [0.1, 0.4, 0.6, 0.8], 1.0, "account")

    assert result.retrieval == 1.0
    assert result.final_score == 0.97


@pytest.mark.parametrize(
    ("confidence", "expected"),
    [(0.749, "escalate"), (0.750, "autonomous_send")],
)
def test_router_threshold_boundary(monkeypatch, confidence, expected):
    monkeypatch.setattr("app.agent.router.settings.default_confidence_threshold", 0.75)

    result = route_decision(confidence, None, True, "general", "medium", "neutral")

    assert result.action == expected
    assert result.forced is False


@pytest.mark.parametrize(
    ("profile", "policy_passed", "urgency", "sentiment", "reason_fragment"),
    [
        ({"status": "fraud_flagged"}, True, "low", "neutral", "fraud-flagged"),
        (None, False, "low", "neutral", "failed policy"),
        (None, True, "urgent", "angry", "Human empathy"),
    ],
)
def test_router_hard_rules_force_escalation(
    profile, policy_passed, urgency, sentiment, reason_fragment
):
    result = route_decision(
        1.0, profile, policy_passed, "general", urgency, sentiment
    )

    assert result.action == "escalate"
    assert result.forced is True
    assert reason_fragment in result.reason


@pytest.mark.asyncio
async def test_seed_policy_deterministic_block_skips_llm_judge(monkeypatch):
    async def forbidden_model_call(self, **_kwargs):
        raise AssertionError("A deterministic block must short-circuit the LLM judge")

    monkeypatch.setattr(LLMClient, "complete", forbidden_model_call)
    policy = parse_policy_yaml(HELIOGRAPH_POLICY_YAML)

    result = await evaluate_policy(policy, "We will refund $250 tomorrow.")

    assert len(policy.rules) == 6
    assert result.passed is False
    assert {violation.rule_name for violation in result.violations} >= {
        "no_guaranteed_refunds",
        "no_large_promises",
    }
    assert result.cost_usd == Decimal("0")


@pytest.mark.asyncio
async def test_unparseable_llm_judge_is_fail_safe_and_retains_usage(monkeypatch):
    calls = install_llm_script(monkeypatch, "not-json")
    policy = parse_policy_yaml(
        """
name: judge_only
version: 1
rules:
  - name: no_deadlines
    type: llm_judge
    criterion: Do not promise a deadline.
    severity: block
"""
    )

    result = await evaluate_policy(policy, "We will fix this Friday.", model=MODEL)

    assert result.passed is None
    assert result.violations == []
    assert len(result.evaluation_errors) == 1
    assert result.pass_rate == 0.0
    assert result.cost_usd == Decimal("0.000027")
    assert len(calls) == 1


@pytest.mark.asyncio
async def test_end_to_end_auto_resolution_persists_steps_cost_and_events(monkeypatch):
    calls = install_llm_script(
        monkeypatch,
        '{"category":"password_reset","urgency":"medium","sentiment":"neutral","reasoning":"Login issue"}',
        '{"action":"tool","tool_name":"crm_lookup","tool_args":{"email":"raj.mehta@example.com"},"reasoning":"Profile first"}',
        '{"action":"respond","reasoning":"Profile gathered"}',
        "I can help you reset your password. Let me know if the link has expired.",
    )
    events = install_event_recorder(monkeypatch)
    session = BehaviorSession()
    ticket = make_ticket()

    conversation = await run_agent_loop(session, ticket, model=MODEL)

    steps = session.rows(AgentStep)
    assert [step.step_type for step in steps] == [
        AgentStepType.classify,
        AgentStepType.plan,
        AgentStepType.tool_call,
        AgentStepType.plan,
        AgentStepType.draft,
        AgentStepType.validate,
        AgentStepType.score,
        AgentStepType.route,
    ]
    assert conversation.status == ConversationStatus.completed
    assert conversation.final_decision == FinalDecision.autonomous_send
    assert ticket.status == TicketStatus.resolved_auto
    assert conversation.confidence == Decimal("0.759")
    assert conversation.total_tokens_in == 400
    assert conversation.total_tokens_out == 80
    assert conversation.total_cost_usd == Decimal("0.000108")
    assert len(calls) == 4
    assert session.commit_count == 1
    tool_call = session.rows(ToolCall)[0]
    assert tool_call.tool_name == "crm_lookup"
    assert tool_call.result["name"] == "Raj Mehta"
    assert tool_call.error is None
    tool_step = next(step for step in steps if step.step_type == AgentStepType.tool_call)
    assert tool_call.step_id == tool_step.id
    assert tool_call.conversation_id == conversation.id
    assert conversation.model_primary == MODEL
    assert conversation.latency_ms >= 0
    assert all(step.latency_ms >= 0 for step in steps)
    assert all(
        step.model == MODEL
        for step in steps
        if step.step_type in {AgentStepType.classify, AgentStepType.plan, AgentStepType.draft}
    )
    route_step = next(step for step in steps if step.step_type == AgentStepType.route)
    assert route_step.input["tool_failures"] == []
    assert route_step.output["forced"] is False
    assert session.rows(Escalation) == []
    assert [event["type"] for event in events] == [
        "conversation_started",
        "step_completed",
        "step_completed",
        "step_completed",
        "step_completed",
        "step_completed",
        "step_completed",
        "conversation_completed",
    ]


@pytest.mark.asyncio
async def test_end_to_end_no_evidence_escalates_low_confidence(monkeypatch):
    install_llm_script(
        monkeypatch,
        '{"category":"billing","urgency":"medium","sentiment":"neutral","reasoning":"Billing question"}',
        '{"action":"respond","reasoning":"No lookup selected"}',
        "Please contact support so we can help with your invoice.",
    )
    install_event_recorder(monkeypatch)
    session = BehaviorSession()
    ticket = make_ticket("unknown@example.com")

    conversation = await run_agent_loop(session, ticket, model=MODEL)

    assert conversation.final_decision == FinalDecision.escalated
    assert conversation.confidence == Decimal("0.587")
    assert ticket.status == TicketStatus.escalated
    escalation = session.rows(Escalation)[0]
    assert escalation.conversation_id == conversation.id
    assert "< threshold" in escalation.reasoning_summary
    score_step = next(
        step for step in session.rows(AgentStep) if step.step_type == AgentStepType.score
    )
    assert score_step.input["retrieval_scores"] == []
    assert score_step.output["retrieval"] == 0.3


@pytest.mark.asyncio
async def test_end_to_end_policy_block_is_persisted_and_forces_escalation(monkeypatch):
    install_llm_script(
        monkeypatch,
        '{"category":"password_reset","urgency":"medium","sentiment":"neutral","reasoning":"Login issue"}',
        '{"action":"respond","reasoning":"Ready"}',
        "We will refund your subscription and help with access.",
    )
    install_event_recorder(monkeypatch)
    session = BehaviorSession(policy=active_policy())
    ticket = make_ticket()

    conversation = await run_agent_loop(session, ticket, model=MODEL)

    assert conversation.final_decision == FinalDecision.escalated
    violations = session.rows(PolicyViolation)
    assert len(violations) == 1
    assert violations[0].policy_id == POLICY_ID
    assert violations[0].conversation_id == conversation.id
    assert violations[0].rule_name == "no_guaranteed_refunds"
    route_step = next(
        step for step in session.rows(AgentStep) if step.step_type == AgentStepType.route
    )
    assert route_step.output["forced"] is True
    assert "failed policy" in route_step.output["reason"]


@pytest.mark.asyncio
async def test_end_to_end_tool_failure_is_persisted_then_routes_by_confidence(monkeypatch):
    install_llm_script(
        monkeypatch,
        '{"category":"billing","urgency":"medium","sentiment":"neutral","reasoning":"Billing issue"}',
        '{"action":"tool","tool_name":"missing_tool","tool_args":{"id":"42"},"reasoning":"Try adapter"}',
        '{"action":"respond","reasoning":"Continue after tool error"}',
        "Support can help investigate your invoice.",
    )
    events = install_event_recorder(monkeypatch)
    session = BehaviorSession()
    ticket = make_ticket()

    conversation = await run_agent_loop(session, ticket, model=MODEL)

    tool_call = session.rows(ToolCall)[0]
    assert tool_call.error == "Unknown tool: missing_tool"
    assert tool_call.result == {}
    tool_event = next(event for event in events if "has_error" in event)
    assert tool_event["has_error"] is True
    assert conversation.final_decision == FinalDecision.escalated
    route_step = next(
        step for step in session.rows(AgentStep) if step.step_type == AgentStepType.route
    )
    assert route_step.output["forced"] is True
    assert "Tool execution failed" in route_step.output["reason"]


@pytest.mark.asyncio
async def test_end_to_end_malformed_classifier_marks_failure_and_reraises(monkeypatch):
    install_llm_script(monkeypatch, "not-json")
    install_event_recorder(monkeypatch)
    session = BehaviorSession()
    ticket = make_ticket()

    with pytest.raises(ValueError, match="Classifier returned invalid JSON"):
        await run_agent_loop(session, ticket, model=MODEL)

    conversation = session.rows(Conversation)[0]
    assert conversation.status == ConversationStatus.failed
    assert conversation.final_decision is None
    assert ticket.status == TicketStatus.failed
    error_step = session.rows(AgentStep)[0]
    assert error_step.step_type == AgentStepType.error
    assert "Classifier returned invalid JSON" in error_step.output["error"]
    assert session.commit_count == 1


@pytest.mark.asyncio
async def test_end_to_end_retrieval_evidence_reaches_drafter_and_keeps_identity(monkeypatch):
    calls = install_llm_script(
        monkeypatch,
        '{"category":"general","urgency":"medium","sentiment":"neutral","reasoning":"Product question"}',
        '{"action":"tool","tool_name":"kb_search","tool_args":{"query":"reset expiry","top_k":1},"reasoning":"Find documentation"}',
        '{"action":"respond","reasoning":"Evidence gathered"}',
        "Reset links expire after fifteen minutes. Let me know if you need help.",
    )

    async def fake_kb_search(query, top_k=5):
        assert (query, top_k) == ("reset expiry", 1)
        return {
            "hits": [
                {
                    "chunk_id": "chunk-7",
                    "source": "security.md",
                    "chunk_index": 3,
                    "text": "Reset links expire after fifteen minutes.",
                    "similarity": 0.82,
                }
            ],
            "embed_cost_usd": "0.000001",
            "cost_usd": "0.000001",
        }

    monkeypatch.setitem(registry._DISPATCH, "kb_search", fake_kb_search)
    install_event_recorder(monkeypatch)
    session = BehaviorSession()

    conversation = await run_agent_loop(session, make_ticket(), model=MODEL)

    persisted = session.rows(ToolCall)[0].result["hits"][0]
    assert persisted["chunk_id"] == "chunk-7"
    assert persisted["source"] == "security.md"
    drafter_prompt = calls[3]["messages"][0]["content"]
    assert "[0.82] security.md" in drafter_prompt
    assert "Reset links expire after fifteen minutes." in drafter_prompt
    assert conversation.final_decision == FinalDecision.autonomous_send
    assert conversation.total_tokens_in == 400
    assert conversation.total_tokens_out == 80
    assert conversation.total_cost_usd == Decimal("0.000109")
    tool_step = next(
        step
        for step in session.rows(AgentStep)
        if step.step_type == AgentStepType.tool_call
    )
    assert tool_step.cost_usd == Decimal("0.000001")


def test_registered_kb_capability_is_read_only_search():
    tool_names = {tool.name for tool in registry.TOOL_DEFINITIONS}
    kb_tool = next(tool for tool in registry.TOOL_DEFINITIONS if tool.name == "kb_search")

    assert kb_tool.parameters.keys() == {"query", "top_k"}
    assert "search" in kb_tool.description.lower()
    assert tool_names.isdisjoint({"kb_write", "kb_update", "kb_delete"})
