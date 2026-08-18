import json
from decimal import Decimal
from types import SimpleNamespace
import uuid

import pytest

from app.agent.loop import run_agent_loop
from app.db.models import (
    AgentStep,
    AgentStepType,
    Conversation,
    ConversationStatus,
    FinalDecision,
    Policy,
    PromptTemplate,
    TicketStatus,
    ToolCall,
)
from app.llm.client import EmbeddingResponse, LLMClient, LLMResponse
from app.llm.pricing import calculate_cost
from app.tools import registry


MODEL = "gpt-4o-mini"
LLM_COST = Decimal("0.000027")


class CostQuery:
    def __init__(self, model):
        self.model = model

    def filter_by(self, **_kwargs):
        return self

    def first(self):
        if self.model in {Policy, PromptTemplate}:
            return None
        raise AssertionError(f"Unexpected query model: {self.model}")


class CostSession:
    def __init__(self):
        self.added = []
        self.commit_count = 0

    def query(self, model):
        return CostQuery(model)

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


def make_ticket():
    return SimpleNamespace(
        id=uuid.uuid4(),
        subject="How long does a reset link last?",
        body="Please help with account access.",
        customer_email="raj.mehta@example.com",
        status=TicketStatus.pending,
    )


def llm_response(content):
    return LLMResponse(
        content=content,
        model=MODEL,
        tokens_in=100,
        tokens_out=20,
        cost_usd=calculate_cost(MODEL, 100, 20),
        latency_ms=7,
        raw={},
    )


def install_llm_script(monkeypatch, *contents):
    responses = iter(llm_response(content) for content in contents)

    async def scripted_complete(self, **_kwargs):
        try:
            return next(responses)
        except StopIteration as exc:
            raise AssertionError("Unexpected extra model call") from exc

    monkeypatch.setattr(LLMClient, "complete", scripted_complete)


def install_events(monkeypatch):
    async def discard_event(*_args, **_kwargs):
        return None

    monkeypatch.setattr("app.agent.loop._publish_event", discard_event)


def install_standard_script(monkeypatch, tool_name=None):
    planner = (
        json.dumps(
            {
                "action": "tool",
                "tool_name": tool_name,
                "tool_args": {"query": "reset expiry"},
                "reasoning": "Gather context",
            }
        )
        if tool_name
        else '{"action":"respond","reasoning":"Answer directly"}'
    )
    contents = [
        '{"category":"general","urgency":"medium","sentiment":"neutral","reasoning":"Question"}',
        planner,
    ]
    if tool_name:
        contents.append('{"action":"respond","reasoning":"Context gathered"}')
    contents.append("Reset links expire after fifteen minutes.")
    install_llm_script(monkeypatch, *contents)
    install_events(monkeypatch)


@pytest.mark.asyncio
async def test_pure_llm_total_is_unchanged(monkeypatch):
    install_standard_script(monkeypatch)
    session = CostSession()

    conversation = await run_agent_loop(session, make_ticket(), model=MODEL)

    assert conversation.total_tokens_in == 300
    assert conversation.total_tokens_out == 60
    assert conversation.total_cost_usd == LLM_COST * 3
    assert sum(step.cost_usd for step in session.rows(AgentStep)) == LLM_COST * 3


@pytest.mark.asyncio
async def test_explicit_retrieval_cost_enters_trace_and_total_exactly_once(monkeypatch):
    install_standard_script(monkeypatch, "kb_search")

    async def costed_search(**_kwargs):
        return {
            "hits": [],
            "embed_cost_usd": "0.000005",
            "cost_usd": "0.000005",
        }

    monkeypatch.setitem(registry._DISPATCH, "kb_search", costed_search)
    session = CostSession()

    conversation = await run_agent_loop(session, make_ticket(), model=MODEL)

    tool_step = next(
        step for step in session.rows(AgentStep) if step.step_type == AgentStepType.tool_call
    )
    tool_call = session.rows(ToolCall)[0]
    expected_llm_cost = LLM_COST * 4
    assert tool_step.cost_usd == Decimal("0.000005")
    assert tool_call.result["cost_usd"] == "0.000005"
    assert conversation.total_cost_usd == expected_llm_cost + Decimal("0.000005")
    assert sum(step.cost_usd for step in session.rows(AgentStep)) == conversation.total_cost_usd
    assert conversation.total_tokens_in == 400
    assert conversation.total_tokens_out == 80


@pytest.mark.asyncio
async def test_zero_cost_retrieval_does_not_change_total(monkeypatch):
    install_standard_script(monkeypatch, "kb_search")

    async def zero_cost_search(**_kwargs):
        return {"hits": [], "embed_cost_usd": "0", "cost_usd": "0"}

    monkeypatch.setitem(registry._DISPATCH, "kb_search", zero_cost_search)
    session = CostSession()

    conversation = await run_agent_loop(session, make_ticket(), model=MODEL)

    assert conversation.total_cost_usd == LLM_COST * 4
    tool_step = next(
        step for step in session.rows(AgentStep) if step.step_type == AgentStepType.tool_call
    )
    assert tool_step.cost_usd == Decimal("0")


@pytest.mark.asyncio
async def test_failed_retrieval_without_incurred_cost_adds_zero(monkeypatch):
    install_standard_script(monkeypatch, "kb_search")

    async def failed_search(**_kwargs):
        raise RuntimeError("retrieval unavailable before embedding")

    monkeypatch.setitem(registry._DISPATCH, "kb_search", failed_search)
    session = CostSession()

    conversation = await run_agent_loop(session, make_ticket(), model=MODEL)

    assert conversation.total_cost_usd == LLM_COST * 4
    assert session.rows(ToolCall)[0].error == "retrieval unavailable before embedding"
    assert conversation.final_decision == FinalDecision.escalated


@pytest.mark.asyncio
async def test_incurred_retrieval_cost_survives_failure_and_escalation(monkeypatch):
    install_standard_script(monkeypatch, "kb_search")

    async def failed_after_embedding(**_kwargs):
        raise registry.KbSearchError("retrieval failed after embedding", Decimal("0.000006"))

    monkeypatch.setitem(registry._DISPATCH, "kb_search", failed_after_embedding)
    session = CostSession()

    conversation = await run_agent_loop(session, make_ticket(), model=MODEL)

    tool_step = next(
        step for step in session.rows(AgentStep) if step.step_type == AgentStepType.tool_call
    )
    tool_call = session.rows(ToolCall)[0]
    assert tool_step.cost_usd == Decimal("0.000006")
    assert tool_call.result["embed_cost_usd"] == "0.000006"
    assert tool_call.error == "retrieval failed after embedding"
    assert conversation.total_cost_usd == LLM_COST * 4 + Decimal("0.000006")
    assert conversation.final_decision == FinalDecision.escalated


@pytest.mark.asyncio
async def test_kb_adapter_retains_embedding_cost_when_chroma_fails(monkeypatch):
    async def fake_embed(self, **_kwargs):
        return EmbeddingResponse(
            vectors=[[0.1, 0.2]],
            model="text-embedding-3-small",
            tokens_in=50,
            cost_usd=Decimal("0.000001"),
            latency_ms=3,
        )

    class FailingCollection:
        def query(self, **_kwargs):
            raise RuntimeError("deterministic Chroma failure")

    monkeypatch.setattr(LLMClient, "embed", fake_embed)
    monkeypatch.setattr("app.tools.kb_search.get_kb_collection", lambda: FailingCollection())

    result = await registry.execute_tool("kb_search", {"query": "reset expiry"})

    assert result.error == "deterministic Chroma failure"
    assert result.cost_usd == Decimal("0.000001")
    assert result.result == {
        "embed_cost_usd": "0.000001",
        "cost_usd": "0.000001",
    }


@pytest.mark.asyncio
@pytest.mark.parametrize("tool_name,args", [
    ("crm_lookup", {"email": "raj.mehta@example.com"}),
    ("order_lookup", {"email": "raj.mehta@example.com"}),
])
async def test_deterministic_demo_adapters_do_not_fabricate_cost(tool_name, args):
    result = await registry.execute_tool(tool_name, args)

    assert result.error is None
    assert result.cost_usd == Decimal("0")
    assert "cost_usd" not in result.result


@pytest.mark.asyncio
async def test_replay_execution_does_not_inherit_prior_accounting(monkeypatch):
    install_standard_script(monkeypatch)
    ticket = make_ticket()
    replay = Conversation(
        id=uuid.uuid4(),
        ticket_id=ticket.id,
        status=ConversationStatus.running,
        model_primary="stale-model",
        total_tokens_in=999,
        total_tokens_out=888,
        total_cost_usd=Decimal("9.999999"),
    )
    session = CostSession()

    conversation = await run_agent_loop(
        session,
        ticket,
        model=MODEL,
        conversation=replay,
    )

    assert conversation is replay
    assert conversation.total_tokens_in == 300
    assert conversation.total_tokens_out == 60
    assert conversation.total_cost_usd == LLM_COST * 3
    assert conversation.model_primary == MODEL
