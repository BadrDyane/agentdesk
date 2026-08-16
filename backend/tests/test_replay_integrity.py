import asyncio
from concurrent.futures import ThreadPoolExecutor
from threading import Barrier, Lock
from types import SimpleNamespace
import uuid

from fastapi import BackgroundTasks, HTTPException
import pytest
from sqlalchemy.exc import IntegrityError

from app.agent import loop as agent_loop
from app.api.routes import conversations as conversation_routes
from app.db.models import Conversation, ConversationStatus, Ticket, TicketStatus
import app.db.session as db_session


TICKET_ID = uuid.UUID("00000000-0000-0000-0000-000000000401")
SOURCE_A_ID = uuid.UUID("00000000-0000-0000-0000-000000000501")
SOURCE_B_ID = uuid.UUID("00000000-0000-0000-0000-000000000502")


def make_source(source_id, *, parent_id=None, status=ConversationStatus.completed):
    return SimpleNamespace(
        id=source_id,
        ticket_id=TICKET_ID,
        parent_conversation_id=parent_id,
        status=status,
    )


def make_ticket():
    return SimpleNamespace(
        id=TICKET_ID,
        subject="Replay integrity",
        body="Test body",
        customer_email="customer@example.com",
        status=TicketStatus.resolved_auto,
    )


class ReservationStore:
    """Thread-safe fake of the migration's active-replay uniqueness rule."""

    def __init__(self, *sources, commit_barrier=None):
        self.conversations = {source.id: source for source in sources}
        self.ticket = make_ticket()
        self.commit_barrier = commit_barrier
        self.lock = Lock()

    def session(self):
        return ReservationSession(self)

    def active_replays(self):
        return [
            conversation
            for conversation in self.conversations.values()
            if conversation.parent_conversation_id is not None
            and conversation.status == ConversationStatus.running
        ]


class ReservationSession:
    def __init__(self, store):
        self.store = store
        self.pending = None
        self.closed = False

    def get(self, model, identifier):
        if model is Conversation:
            return self.store.conversations.get(identifier)
        if model is Ticket and identifier == self.store.ticket.id:
            return self.store.ticket
        return None

    def add(self, value):
        self.pending = value

    def flush(self):
        return None

    def commit(self):
        if self.pending is None:
            return
        if self.store.commit_barrier is not None:
            self.store.commit_barrier.wait(timeout=2)
        with self.store.lock:
            if any(
                replay.ticket_id == self.pending.ticket_id
                for replay in self.store.active_replays()
            ):
                raise IntegrityError("insert replay", {}, RuntimeError("unique violation"))
            self.store.conversations[self.pending.id] = self.pending
            self.pending = None

    def rollback(self):
        self.pending = None

    def close(self):
        self.closed = True


def reserve_replay(store, source_id, model="replay-model"):
    background_tasks = BackgroundTasks()
    response = asyncio.run(
        conversation_routes.replay_conversation(
            conversation_id=source_id,
            req=conversation_routes.ReplayRequest(model_override=model),
            session=store.session(),
            background_tasks=background_tasks,
        )
    )
    return response, background_tasks


def test_replay_reservation_persists_parent_and_keeps_source_immutable():
    source = make_source(SOURCE_A_ID)
    source_before = vars(source).copy()
    store = ReservationStore(source)

    response, background_tasks = reserve_replay(store, source.id)
    replay = store.conversations[response.conversation_id]

    assert vars(source) == source_before
    assert replay.parent_conversation_id == source.id
    assert replay.ticket_id == source.ticket_id
    assert replay.status == ConversationStatus.running
    assert response.parent_conversation_id == source.id
    assert background_tasks.tasks[0].args == (TICKET_ID, replay.id)


def test_replaying_a_replay_preserves_immediate_parent_lineage():
    original = make_source(SOURCE_A_ID)
    store = ReservationStore(original)
    replay_a_response, _ = reserve_replay(store, original.id, "model-a")
    replay_a = store.conversations[replay_a_response.conversation_id]
    replay_a.status = ConversationStatus.completed

    replay_b_response, _ = reserve_replay(store, replay_a.id, "model-b")
    replay_b = store.conversations[replay_b_response.conversation_id]

    assert replay_a.parent_conversation_id == original.id
    assert replay_b.parent_conversation_id == replay_a.id


def test_duplicate_request_is_rejected_while_same_replay_is_running():
    source = make_source(SOURCE_A_ID)
    store = ReservationStore(source)
    first_response, _ = reserve_replay(store, source.id)

    with pytest.raises(HTTPException) as exc_info:
        reserve_replay(store, source.id)

    assert exc_info.value.status_code == 409
    assert len(store.active_replays()) == 1
    assert store.active_replays()[0].id == first_response.conversation_id


def test_overlapping_requests_for_same_ticket_schedule_only_one_agent_run():
    source_a = make_source(SOURCE_A_ID)
    source_b = make_source(SOURCE_B_ID)
    store = ReservationStore(source_a, source_b, commit_barrier=Barrier(2))

    def attempt(source_id):
        try:
            return reserve_replay(store, source_id)
        except HTTPException as exc:
            return exc, None

    with ThreadPoolExecutor(max_workers=2) as executor:
        results = list(executor.map(attempt, [source_a.id, source_b.id]))

    successes = [result for result in results if not isinstance(result[0], HTTPException)]
    conflicts = [result for result in results if isinstance(result[0], HTTPException)]

    assert len(successes) == 1
    assert len(conflicts) == 1
    assert conflicts[0][0].status_code == 409
    assert len(store.active_replays()) == 1
    assert sum(len(tasks.tasks) for _, tasks in successes) == 1


@pytest.mark.asyncio
async def test_failed_replay_releases_claim_for_later_retry(monkeypatch):
    source = make_source(SOURCE_A_ID)
    store = ReservationStore(source)
    first_response = await conversation_routes.replay_conversation(
        conversation_id=source.id,
        req=conversation_routes.ReplayRequest(model_override="failing-model"),
        session=store.session(),
        background_tasks=BackgroundTasks(),
    )
    first_replay = store.conversations[first_response.conversation_id]
    background_session = store.session()

    async def failing_run_agent_loop(
        _session,
        _ticket,
        model=None,
        conversation=None,
    ):
        assert model == "failing-model"
        assert conversation is first_replay
        raise RuntimeError("controlled agent failure")

    monkeypatch.setattr(db_session, "SessionLocal", lambda: background_session)
    monkeypatch.setattr(agent_loop, "run_agent_loop", failing_run_agent_loop)

    with pytest.raises(RuntimeError, match="controlled agent failure"):
        await conversation_routes._run_replay_background(TICKET_ID, first_replay.id)

    assert first_replay.status == ConversationStatus.failed
    assert background_session.closed is True

    retry_response = await conversation_routes.replay_conversation(
        conversation_id=source.id,
        req=conversation_routes.ReplayRequest(model_override="retry-model"),
        session=store.session(),
        background_tasks=BackgroundTasks(),
    )
    assert retry_response.conversation_id != first_replay.id
    assert len(store.active_replays()) == 1


def test_completed_replay_allows_later_intentional_replay():
    source = make_source(SOURCE_A_ID)
    store = ReservationStore(source)
    first_response, _ = reserve_replay(store, source.id)
    store.conversations[first_response.conversation_id].status = ConversationStatus.completed

    second_response, _ = reserve_replay(store, source.id, "different-model")

    assert second_response.conversation_id != first_response.conversation_id
    assert len(store.active_replays()) == 1


def test_running_source_conversation_cannot_be_replayed():
    source = make_source(SOURCE_A_ID, status=ConversationStatus.running)
    store = ReservationStore(source)

    with pytest.raises(HTTPException) as exc_info:
        reserve_replay(store, source.id)

    assert exc_info.value.status_code == 409
    assert store.active_replays() == []


def test_model_declares_cross_process_replay_invariant_and_lineage_index():
    indexes = {index.name: index for index in Conversation.__table__.indexes}
    active_index = indexes["uq_conversations_ticket_active_replay"]

    assert active_index.unique is True
    assert [column.name for column in active_index.columns] == ["ticket_id"]
    assert "parent_conversation_id IS NOT NULL" in str(
        active_index.dialect_options["postgresql"]["where"]
    )
    assert "status = 'running'" in str(
        active_index.dialect_options["postgresql"]["where"]
    )
    assert [
        column.name for column in indexes["ix_conversations_parent"].columns
    ] == ["parent_conversation_id"]
