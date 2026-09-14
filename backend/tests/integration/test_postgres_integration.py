from concurrent.futures import ThreadPoolExecutor
from decimal import Decimal
import json
from threading import Barrier
import uuid

from alembic import command
from alembic.migration import MigrationContext
from alembic.script import ScriptDirectory
from fastapi.testclient import TestClient
import pytest
from sqlalchemy import inspect, select, text
from sqlalchemy.exc import IntegrityError

from app.agent.loop import run_agent_loop
from app.config import settings
from app.db.models import (
    AgentStep,
    AgentStepType,
    Conversation,
    ConversationStatus,
    Escalation,
    EscalationStatus,
    FinalDecision,
    Policy,
    PolicyViolation,
    PolicyViolationSeverity,
    Ticket,
    TicketChannel,
    TicketStatus,
    ToolCall,
)
from app.db.session import get_session
from app.llm.client import LLMClient, LLMResponse
from app.llm.pricing import calculate_cost
from app.main import app
from app.api.routes import conversations as conversation_routes


pytestmark = pytest.mark.integration
HEAD_REVISION = "7c9e2f4a1b6d"
BASE_REVISION = "fa35cec389a9"
MODEL = "gpt-4o-mini"
AGENTDESK_ENUM_TYPES = {
    "agent_step_type",
    "conversation_status",
    "escalation_status",
    "final_decision",
    "plan_tier",
    "policy_violation_severity",
    "ticket_channel",
    "ticket_status",
}


def make_ticket(suffix: str = "ticket") -> Ticket:
    return Ticket(
        external_id=f"integration-{suffix}-{uuid.uuid4()}",
        channel=TicketChannel.api,
        subject="Password reset link",
        body="How long does the reset link last?",
        customer_email="raj.mehta@example.com",
        status=TicketStatus.pending,
    )


def add_source(session, ticket: Ticket, *, model: str = MODEL) -> Conversation:
    session.add(ticket)
    session.flush()
    source = Conversation(
        ticket_id=ticket.id,
        status=ConversationStatus.completed,
        final_decision=FinalDecision.autonomous_send,
        model_primary=model,
    )
    session.add(source)
    session.flush()
    return source


def test_empty_database_migrates_to_single_head_and_expected_schema(
    postgres_engine, alembic_config
):
    script = ScriptDirectory.from_config(alembic_config)
    revisions = list(script.walk_revisions())

    assert script.get_heads() == [HEAD_REVISION]
    assert [(revision.revision, revision.down_revision) for revision in revisions] == [
        (HEAD_REVISION, BASE_REVISION),
        (BASE_REVISION, None),
    ]

    expected_tables = {
        "agent_steps",
        "conversations",
        "customers",
        "escalations",
        "kb_chunks",
        "kb_documents",
        "policies",
        "policy_violations",
        "prompt_templates",
        "tickets",
        "tool_calls",
    }
    inspector = inspect(postgres_engine)
    assert set(inspector.get_table_names()) == expected_tables | {"alembic_version"}

    with postgres_engine.connect() as connection:
        assert MigrationContext.configure(connection).get_current_revision() == HEAD_REVISION
        indexes = {
            row.name: row
            for row in connection.execute(
                text(
                    """
                    SELECT indexname AS name, indexdef AS definition
                    FROM pg_indexes
                    WHERE schemaname = current_schema() AND tablename = 'conversations'
                    """
                )
            ).mappings()
        }
        assert "ix_conversations_parent" in indexes
        replay_index = indexes["uq_conversations_ticket_active_replay"].definition
        assert "UNIQUE INDEX" in replay_index
        assert "parent_conversation_id IS NOT NULL" in replay_index
        assert "status = 'running'::conversation_status" in replay_index

    expected_foreign_keys = {
        "conversations": {"tickets", "conversations", "policies"},
        "agent_steps": {"conversations", "prompt_templates"},
        "tool_calls": {"conversations", "agent_steps"},
        "policy_violations": {"conversations", "policies"},
        "escalations": {"conversations"},
    }
    for table, referred_tables in expected_foreign_keys.items():
        actual = {fk["referred_table"] for fk in inspector.get_foreign_keys(table)}
        assert actual == referred_tables

    command.downgrade(alembic_config, BASE_REVISION)
    downgraded_indexes = {index["name"] for index in inspect(postgres_engine).get_indexes("conversations")}
    assert "ix_conversations_parent" not in downgraded_indexes
    assert "uq_conversations_ticket_active_replay" not in downgraded_indexes
    command.upgrade(alembic_config, "head")
    with postgres_engine.connect() as connection:
        assert MigrationContext.configure(connection).get_current_revision() == HEAD_REVISION

    command.downgrade(alembic_config, "base")
    with postgres_engine.connect() as connection:
        remaining_enums = set(
            connection.scalars(
                text(
                    """
                    SELECT typname
                    FROM pg_type AS type
                    JOIN pg_namespace AS namespace ON namespace.oid = type.typnamespace
                    WHERE namespace.nspname = current_schema() AND type.typtype = 'e'
                    """
                )
            )
        )
        assert remaining_enums.isdisjoint(AGENTDESK_ENUM_TYPES)
    command.upgrade(alembic_config, "head")
    with postgres_engine.connect() as connection:
        assert MigrationContext.configure(connection).get_current_revision() == HEAD_REVISION


def test_real_orm_graph_persists_and_is_visible_in_new_session(postgres_session_factory):
    with postgres_session_factory() as session:
        policy = Policy(
            name=f"integration-policy-{uuid.uuid4()}",
            version=1,
            dsl_yaml="name: integration\nversion: 1\nrules: []\n",
            parsed={"rules": []},
            is_active=False,
        )
        ticket = make_ticket("orm")
        session.add_all([policy, ticket])
        session.flush()
        conversation = Conversation(
            ticket_id=ticket.id,
            status=ConversationStatus.completed,
            final_decision=FinalDecision.escalated,
            model_primary=MODEL,
            policy_id=policy.id,
            total_tokens_in=10,
            total_tokens_out=4,
            total_cost_usd=Decimal("0.000004"),
        )
        session.add(conversation)
        session.flush()
        step = AgentStep(
            conversation_id=conversation.id,
            step_index=0,
            step_type=AgentStepType.tool_call,
            input={"tool_name": "kb_search"},
            output={"result": {"hits": []}},
            cost_usd=Decimal("0.000001"),
        )
        session.add(step)
        session.flush()
        tool_call = ToolCall(
            conversation_id=conversation.id,
            step_id=step.id,
            tool_name="kb_search",
            args={"query": "reset"},
            result={"hits": [], "cost_usd": "0.000001"},
        )
        violation = PolicyViolation(
            conversation_id=conversation.id,
            policy_id=policy.id,
            rule_name="integration_rule",
            severity=PolicyViolationSeverity.warn,
            details={"source": "integration"},
        )
        escalation = Escalation(
            conversation_id=conversation.id,
            status=EscalationStatus.open,
            draft_response="Draft response",
            reasoning_summary="Integration verification",
        )
        session.add_all([tool_call, violation, escalation])
        session.commit()
        ids = {
            "ticket": ticket.id,
            "conversation": conversation.id,
            "step": step.id,
            "tool": tool_call.id,
            "violation": violation.id,
            "escalation": escalation.id,
        }
        assert all(ids.values())

    with postgres_session_factory() as session:
        conversation = session.get(Conversation, ids["conversation"])
        assert conversation.ticket_id == ids["ticket"]
        assert session.get(AgentStep, ids["step"]).conversation_id == conversation.id
        persisted_tool = session.get(ToolCall, ids["tool"])
        assert (persisted_tool.conversation_id, persisted_tool.step_id) == (
            conversation.id,
            ids["step"],
        )
        assert session.get(PolicyViolation, ids["violation"]).conversation_id == conversation.id
        assert session.get(Escalation, ids["escalation"]).conversation_id == conversation.id


def test_replay_lineage_persists_immediate_parents_without_mutating_sources(
    postgres_session_factory,
):
    with postgres_session_factory() as session:
        source = add_source(session, make_ticket("lineage"), model="source-model")
        replay_a = Conversation(
            ticket_id=source.ticket_id,
            parent_conversation_id=source.id,
            status=ConversationStatus.completed,
            model_primary="replay-a-model",
        )
        session.add(replay_a)
        session.flush()
        replay_b = Conversation(
            ticket_id=source.ticket_id,
            parent_conversation_id=replay_a.id,
            status=ConversationStatus.completed,
            model_primary="replay-b-model",
        )
        session.add(replay_b)
        session.commit()
        ids = source.id, replay_a.id, replay_b.id

    with postgres_session_factory() as session:
        source, replay_a, replay_b = [session.get(Conversation, value) for value in ids]
        assert source.parent_conversation_id is None
        assert source.model_primary == "source-model"
        assert source.status == ConversationStatus.completed
        assert replay_a.parent_conversation_id == source.id
        assert replay_b.parent_conversation_id == replay_a.id


def test_postgres_arbitrates_overlapping_active_replay_reservations(
    postgres_session_factory,
):
    with postgres_session_factory() as session:
        source = add_source(session, make_ticket("concurrency"))
        session.commit()
        ticket_id, source_id = source.ticket_id, source.id

    barrier = Barrier(2)

    def reserve_replay():
        with postgres_session_factory() as session:
            candidate = Conversation(
                ticket_id=ticket_id,
                parent_conversation_id=source_id,
                status=ConversationStatus.running,
                model_primary=MODEL,
            )
            session.add(candidate)
            barrier.wait(timeout=5)
            try:
                session.commit()
                return "committed", candidate.id
            except IntegrityError as exc:
                session.rollback()
                assert "uq_conversations_ticket_active_replay" in str(exc.orig)
                return "conflict", None

    with ThreadPoolExecutor(max_workers=2) as executor:
        results = list(executor.map(lambda _: reserve_replay(), range(2)))

    assert sorted(result[0] for result in results) == ["committed", "conflict"]
    with postgres_session_factory() as session:
        active = session.scalars(
            select(Conversation).where(
                Conversation.ticket_id == ticket_id,
                Conversation.parent_conversation_id.is_not(None),
                Conversation.status == ConversationStatus.running,
            )
        ).all()
        assert len(active) == 1


def test_partial_constraint_releases_and_is_scoped_per_ticket(postgres_session_factory):
    with postgres_session_factory() as session:
        source_a = add_source(session, make_ticket("release-a"))
        source_b = add_source(session, make_ticket("release-b"))
        session.commit()

        replay_a1 = Conversation(
            ticket_id=source_a.ticket_id,
            parent_conversation_id=source_a.id,
            status=ConversationStatus.running,
        )
        replay_b1 = Conversation(
            ticket_id=source_b.ticket_id,
            parent_conversation_id=source_b.id,
            status=ConversationStatus.running,
        )
        session.add_all([replay_a1, replay_b1])
        session.commit()

        replay_a1.status = ConversationStatus.failed
        session.commit()
        replay_a2 = Conversation(
            ticket_id=source_a.ticket_id,
            parent_conversation_id=source_a.id,
            status=ConversationStatus.running,
        )
        session.add(replay_a2)
        session.commit()
        assert replay_a2.id != replay_a1.id

    with postgres_session_factory() as session:
        active_ticket_ids = set(
            session.scalars(
                select(Conversation.ticket_id).where(
                    Conversation.parent_conversation_id.is_not(None),
                    Conversation.status == ConversationStatus.running,
                )
            ).all()
        )
        assert active_ticket_ids == {source_a.ticket_id, source_b.ticket_id}


def test_replay_api_requires_auth_and_returns_postgres_conflict(
    postgres_session_factory, monkeypatch
):
    with postgres_session_factory() as session:
        source = add_source(session, make_ticket("api"))
        session.commit()
        source_id = source.id

    async def hold_reserved_replay(*_args):
        return None

    def real_session_override():
        with postgres_session_factory() as session:
            yield session

    monkeypatch.setattr(settings, "operator_bearer_token", "integration-operator-token")
    monkeypatch.setattr(conversation_routes, "_run_replay_background", hold_reserved_replay)
    app.dependency_overrides[get_session] = real_session_override
    try:
        with TestClient(app) as client:
            path = f"/api/conversations/{source_id}/replay"
            assert client.post(path, json={}).status_code == 401
            headers = {"Authorization": "Bearer integration-operator-token"}
            first = client.post(path, json={"model_override": "integration-model"}, headers=headers)
            second = client.post(path, json={}, headers=headers)
    finally:
        app.dependency_overrides.pop(get_session, None)

    assert first.status_code == 200
    assert first.json()["parent_conversation_id"] == str(source_id)
    assert second.status_code == 409
    with postgres_session_factory() as session:
        children = session.scalars(
            select(Conversation).where(Conversation.parent_conversation_id == source_id)
        ).all()
        assert len(children) == 1
        assert str(children[0].id) == first.json()["conversation_id"]


def test_rollback_and_conflict_rollback_leave_database_and_session_reusable(
    postgres_session_factory,
):
    rolled_back_id = uuid.uuid4()
    with postgres_session_factory() as session:
        session.add(
            Ticket(
                id=rolled_back_id,
                external_id=f"rollback-{rolled_back_id}",
                channel=TicketChannel.api,
                subject="Rollback",
                body="Uncommitted",
                customer_email="rollback@example.com",
            )
        )
        session.flush()
        session.rollback()
    with postgres_session_factory() as session:
        assert session.get(Ticket, rolled_back_id) is None

        source = add_source(session, make_ticket("transaction"))
        active = Conversation(
            ticket_id=source.ticket_id,
            parent_conversation_id=source.id,
            status=ConversationStatus.running,
        )
        session.add(active)
        session.commit()
        ticket_id, source_id = source.ticket_id, source.id

    with postgres_session_factory() as session:
        session.add(
            Conversation(
                ticket_id=ticket_id,
                parent_conversation_id=source_id,
                status=ConversationStatus.running,
            )
        )
        with pytest.raises(IntegrityError):
            session.commit()
        session.rollback()
        assert session.scalar(select(Ticket.id).where(Ticket.id == ticket_id)) == ticket_id
        reusable_ticket = make_ticket("reusable")
        session.add(reusable_ticket)
        session.commit()
        assert reusable_ticket.id is not None

    with postgres_session_factory() as session:
        active_count = session.scalar(
            select(text("count(*)")).select_from(Conversation).where(
                Conversation.ticket_id == ticket_id,
                Conversation.parent_conversation_id.is_not(None),
                Conversation.status == ConversationStatus.running,
            )
        )
        assert active_count == 1


@pytest.mark.asyncio
async def test_deterministic_agent_loop_commits_real_postgres_trace(
    postgres_session_factory, monkeypatch
):
    contents = iter(
        [
            '{"category":"password_reset","urgency":"medium","sentiment":"neutral","reasoning":"Login issue"}',
            json.dumps(
                {
                    "action": "tool",
                    "tool_name": "crm_lookup",
                    "tool_args": {"email": "raj.mehta@example.com"},
                    "reasoning": "Load the deterministic profile",
                }
            ),
            '{"action":"respond","reasoning":"Profile gathered"}',
            "I can help you reset your password.",
        ]
    )

    async def scripted_complete(self, **_kwargs):
        return LLMResponse(
            content=next(contents),
            model=MODEL,
            tokens_in=100,
            tokens_out=20,
            cost_usd=calculate_cost(MODEL, 100, 20),
            latency_ms=7,
            raw={},
        )

    async def discard_event(*_args, **_kwargs):
        return None

    monkeypatch.setattr(LLMClient, "complete", scripted_complete)
    monkeypatch.setattr("app.agent.loop._publish_event", discard_event)

    with postgres_session_factory() as session:
        ticket = make_ticket("agent")
        session.add(ticket)
        session.commit()
        conversation = await run_agent_loop(session, ticket, model=MODEL)
        conversation_id, ticket_id = conversation.id, ticket.id

    with postgres_session_factory() as session:
        conversation = session.get(Conversation, conversation_id)
        ticket = session.get(Ticket, ticket_id)
        steps = session.scalars(
            select(AgentStep)
            .where(AgentStep.conversation_id == conversation_id)
            .order_by(AgentStep.step_index)
        ).all()
        tool_calls = session.scalars(
            select(ToolCall).where(ToolCall.conversation_id == conversation_id)
        ).all()
        assert conversation.status == ConversationStatus.completed
        assert conversation.final_decision == FinalDecision.autonomous_send
        assert conversation.model_primary == MODEL
        assert conversation.total_tokens_in == 400
        assert conversation.total_tokens_out == 80
        assert conversation.total_cost_usd == Decimal("0.000108")
        assert ticket.status == TicketStatus.resolved_auto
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
        assert len(tool_calls) == 1
        assert tool_calls[0].tool_name == "crm_lookup"
        assert session.scalar(
            select(text("count(*)")).select_from(Escalation).where(
                Escalation.conversation_id == conversation_id
            )
        ) == 0
