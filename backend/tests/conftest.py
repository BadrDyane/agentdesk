from types import SimpleNamespace
import uuid

import pytest
from fastapi.testclient import TestClient

from app.config import settings
from app.db.session import get_session
from app.main import app
import app.main as main_module


class FakeQuery:
    def filter_by(self, **_kwargs):
        return self

    def filter(self, *_args):
        return self

    def order_by(self, *_args):
        return self

    def limit(self, _limit):
        return self

    def all(self):
        return []

    def first(self):
        return SimpleNamespace(id=uuid.UUID("00000000-0000-0000-0000-000000000001"))


class FakeSession:
    def query(self, _model):
        return FakeQuery()


class FakeConnection:
    def __enter__(self):
        return self

    def __exit__(self, *_args):
        return None

    def execute(self, _statement):
        return None


class FakeEngine:
    def connect(self):
        return FakeConnection()


@pytest.fixture
def client(monkeypatch):
    monkeypatch.setattr(settings, "operator_bearer_token", "test-operator-token")
    monkeypatch.setattr(settings, "webhook_hmac_secret", "test-webhook-secret")
    monkeypatch.setattr(main_module, "_engine", FakeEngine())

    def override_session():
        yield FakeSession()

    app.dependency_overrides[get_session] = override_session
    with TestClient(app) as test_client:
        yield test_client
    app.dependency_overrides.clear()
