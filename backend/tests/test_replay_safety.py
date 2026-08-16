import asyncio
from decimal import Decimal
from types import SimpleNamespace
import uuid

import pytest
from fastapi import BackgroundTasks

from app.agent import loop as agent_loop
from app.agent.classifier import ClassificationResult
from app.agent.drafter import DraftResult
from app.agent.planner import PlannerAction
from app.api.routes import conversations as conversation_routes
from app.config import settings
from app.db.models import Conversation, TicketStatus
import app.db.session as db_session


SOURCE_ID = uuid.UUID("00000000-0000-0000-0000-000000000101")
TICKET_ID = uuid.UUID("00000000-0000-0000-0000-000000000201")


class RecordingSession:
    def __init__(self, ticket=None):
        self.ticket = ticket
        self.added = []
        self.commit_count = 0
        self.closed = False

    def get(self, _model, _identifier):
        return self.ticket

    def add(self, value):
        self.added.append(value)

    def flush(self):
        return None

    def commit(self):
        self.commit_count += 1

    def close(self):
        self.closed = True


def make_ticket(ticket_id=TICKET_ID):
    return SimpleNamespace(
        id=ticket_id,
        subject="Replay subject",
        body="Replay body",
        customer_email="customer@example.com",
        status=TicketStatus.resolved_auto,
    )


@pytest.mark.parametrize(
    ("model_override", "expected_model"),
    [(None, "configured-primary"), ("replay-model", "replay-model")],
)
@pytest.mark.asyncio
async def test_agent_loop_uses_request_model_or_configured_default(
    monkeypatch,
    model_override,
    expected_model,
):
    monkeypatch.setattr(settings, "model_primary", "configured-primary")
    observed_models = []

    async def fake_classify_ticket(*, model, **_kwargs):
        observed_models.append(("classify", model))
        return ClassificationResult(
            category="general",
            urgency="low",
            sentiment="neutral",
            reasoning="test",
            tokens_in=1,
            tokens_out=1,
            cost_usd=Decimal("0"),
            latency_ms=1,
            model=model,
        )

    async def fake_plan_next_action(*, model, **_kwargs):
        observed_models.append(("plan", model))
        return PlannerAction(action_type="respond", model=model)

    async def fake_draft_response(*, model, **_kwargs):
        observed_models.append(("draft", model))
        return DraftResult(
            response_text="Test response",
            tokens_in=1,
            tokens_out=1,
            cost_usd=Decimal("0"),
            latency_ms=1,
            model=model,
        )

    async def fake_validate_draft(*, model, **_kwargs):
        observed_models.append(("validate", model))
        return None, None

    async def fake_publish_event(*_args, **_kwargs):
        return None

    monkeypatch.setattr(agent_loop, "classify_ticket", fake_classify_ticket)
    monkeypatch.setattr(agent_loop, "plan_next_action", fake_plan_next_action)
    monkeypatch.setattr(agent_loop, "draft_response", fake_draft_response)
    monkeypatch.setattr(agent_loop, "validate_draft", fake_validate_draft)
    monkeypatch.setattr(agent_loop, "_publish_event", fake_publish_event)
    monkeypatch.setattr(
        agent_loop,
        "compute_confidence",
        lambda **_kwargs: SimpleNamespace(
            classifier=0.8,
            retrieval=0.8,
            validation=1.0,
            category_multiplier=1.0,
            raw_score=0.8,
            final_score=0.8,
        ),
    )
    monkeypatch.setattr(
        agent_loop,
        "route_decision",
        lambda **_kwargs: SimpleNamespace(
            action="autonomous_send",
            threshold=0.75,
            reason="test",
            forced=False,
        ),
    )

    session = RecordingSession()
    conversation = await agent_loop.run_agent_loop(
        session,
        make_ticket(),
        model=model_override,
    )

    assert observed_models == [
        ("classify", expected_model),
        ("plan", expected_model),
        ("draft", expected_model),
        ("validate", expected_model),
    ]
    assert conversation.model_primary == expected_model
    assert settings.model_primary == "configured-primary"


@pytest.mark.asyncio
async def test_replay_background_passes_override_without_mutating_settings(monkeypatch):
    monkeypatch.setattr(settings, "model_primary", "configured-primary")
    ticket = make_ticket()
    session = RecordingSession(ticket)
    observed = []

    async def fake_run_agent_loop(_session, replay_ticket, model=None):
        observed.append((replay_ticket.id, model, settings.model_primary))

    monkeypatch.setattr(db_session, "SessionLocal", lambda: session)
    monkeypatch.setattr(agent_loop, "run_agent_loop", fake_run_agent_loop)

    await conversation_routes._run_replay_background(ticket.id, "override-model")

    assert observed == [(ticket.id, "override-model", "configured-primary")]
    assert settings.model_primary == "configured-primary"
    assert session.closed is True


@pytest.mark.asyncio
async def test_replay_failure_leaves_global_settings_unchanged(monkeypatch):
    monkeypatch.setattr(settings, "model_primary", "configured-primary")
    ticket = make_ticket()
    session = RecordingSession(ticket)

    async def failing_run_agent_loop(_session, _ticket, model=None):
        assert model == "failing-model"
        assert settings.model_primary == "configured-primary"
        raise RuntimeError("controlled replay failure")

    monkeypatch.setattr(db_session, "SessionLocal", lambda: session)
    monkeypatch.setattr(agent_loop, "run_agent_loop", failing_run_agent_loop)

    with pytest.raises(RuntimeError, match="controlled replay failure"):
        await conversation_routes._run_replay_background(ticket.id, "failing-model")

    assert settings.model_primary == "configured-primary"
    assert session.closed is True


@pytest.mark.asyncio
async def test_overlapping_replays_keep_model_selection_isolated(monkeypatch):
    monkeypatch.setattr(settings, "model_primary", "configured-primary")
    ticket_a = make_ticket(uuid.UUID("00000000-0000-0000-0000-00000000020a"))
    ticket_b = make_ticket(uuid.UUID("00000000-0000-0000-0000-00000000020b"))
    sessions = iter([RecordingSession(ticket_a), RecordingSession(ticket_b)])
    both_active = asyncio.Event()
    release = asyncio.Event()
    active = 0
    observed = {}

    async def overlapping_run_agent_loop(_session, ticket, model=None):
        nonlocal active
        active += 1
        observed[ticket.id] = model
        assert settings.model_primary == "configured-primary"
        if active == 2:
            both_active.set()
        await release.wait()
        assert settings.model_primary == "configured-primary"
        active -= 1

    monkeypatch.setattr(db_session, "SessionLocal", lambda: next(sessions))
    monkeypatch.setattr(agent_loop, "run_agent_loop", overlapping_run_agent_loop)

    tasks = [
        asyncio.create_task(
            conversation_routes._run_replay_background(ticket_a.id, "model-a")
        ),
        asyncio.create_task(
            conversation_routes._run_replay_background(ticket_b.id, "model-b")
        ),
    ]
    await asyncio.wait_for(both_active.wait(), timeout=1)

    assert active == 2
    assert observed == {ticket_a.id: "model-a", ticket_b.id: "model-b"}
    assert settings.model_primary == "configured-primary"

    release.set()
    await asyncio.gather(*tasks)

    assert active == 0
    assert settings.model_primary == "configured-primary"


@pytest.mark.asyncio
async def test_replay_uses_source_ticket_without_mutating_source_conversation():
    source = SimpleNamespace(id=SOURCE_ID, ticket_id=TICKET_ID)
    source_before = vars(source).copy()
    background_tasks = BackgroundTasks()

    class SourceSession:
        def get(self, model, identifier):
            assert model is Conversation
            assert identifier == SOURCE_ID
            return source

    response = await conversation_routes.replay_conversation(
        conversation_id=SOURCE_ID,
        req=conversation_routes.ReplayRequest(model_override="replay-model"),
        session=SourceSession(),
        background_tasks=background_tasks,
    )

    assert vars(source) == source_before
    assert response.conversation_id == SOURCE_ID
    assert response.parent_conversation_id == SOURCE_ID
    assert len(background_tasks.tasks) == 1
    assert background_tasks.tasks[0].args == (TICKET_ID, "replay-model")


def test_operator_authentication_still_protects_replay(client):
    response = client.post(f"/api/conversations/{SOURCE_ID}/replay", json={})

    assert response.status_code == 401
