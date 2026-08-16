import hashlib
import hmac
import json

import pytest

from app.config import settings


OPERATOR_HEADERS = {"Authorization": "Bearer test-operator-token"}
EXAMPLE_ID = "00000000-0000-0000-0000-000000000001"


def test_health_remains_public(client):
    response = client.get("/health")

    assert response.status_code == 200
    assert response.json()["status"] == "ok"


@pytest.mark.parametrize(
    ("path", "method", "body"),
    [
        ("/api/kb/documents", "GET", None),
        ("/api/tickets/", "GET", None),
        (f"/api/conversations/by-ticket/{EXAMPLE_ID}", "GET", None),
        ("/api/escalations/", "GET", None),
        (f"/api/conversations/{EXAMPLE_ID}/replay", "POST", {}),
        ("/api/streams/dashboard", "GET", None),
    ],
)
def test_operator_surfaces_reject_missing_credentials(client, path, method, body):
    response = client.request(method, path, json=body)

    assert response.status_code == 401
    assert response.headers["www-authenticate"] == "Bearer"


def test_wrong_bearer_token_is_rejected_without_echoing_token(client):
    wrong_token = "distinctive-wrong-token-that-must-not-leak"
    response = client.get(
        "/api/tickets/",
        headers={"Authorization": f"Bearer {wrong_token}"},
    )

    assert response.status_code == 401
    assert wrong_token not in response.text
    assert "test-operator-token" not in response.text


@pytest.mark.parametrize(
    "authorization",
    ["Basic dXNlcjpwYXNz", "Bearer", "NotBearer token"],
)
def test_malformed_authorization_is_rejected(client, authorization):
    response = client.get(
        "/api/tickets/",
        headers={"Authorization": authorization},
    )

    assert response.status_code == 401


def test_valid_operator_token_reaches_kb_endpoint(client):
    response = client.get("/api/kb/documents", headers=OPERATOR_HEADERS)

    assert response.status_code == 200
    assert response.json() == []


@pytest.mark.parametrize("unconfigured_value", ["", "replace-me"])
def test_unconfigured_operator_token_fails_closed(client, monkeypatch, unconfigured_value):
    monkeypatch.setattr(settings, "operator_bearer_token", unconfigured_value)

    response = client.get("/api/kb/documents", headers=OPERATOR_HEADERS)

    assert response.status_code == 503
    assert "test-operator-token" not in response.text


def test_webhook_uses_hmac_without_operator_bearer(client):
    body = json.dumps(
        {
            "subject": "Signed intake",
            "body": "Webhook payload",
            "customer_email": "customer@example.com",
            "external_id": "existing-test-ticket",
        },
        separators=(",", ":"),
    ).encode()
    signature = hmac.new(
        settings.webhook_hmac_secret.encode(),
        body,
        hashlib.sha256,
    ).hexdigest()

    response = client.post(
        "/api/webhooks/intake",
        content=body,
        headers={
            "Content-Type": "application/json",
            "X-Webhook-Signature": signature,
        },
    )

    assert response.status_code == 200
    assert response.json()["status"] == "duplicate"


def test_webhook_hmac_is_still_required(client):
    payload = {
        "subject": "Unsigned intake",
        "body": "Webhook payload",
        "customer_email": "customer@example.com",
    }

    missing = client.post("/api/webhooks/intake", json=payload)
    invalid = client.post(
        "/api/webhooks/intake",
        json=payload,
        headers={"X-Webhook-Signature": "invalid"},
    )

    assert missing.status_code == 401
    assert invalid.status_code == 403


def test_openapi_declares_operator_bearer_only_on_operator_routes(client):
    schema = client.get("/openapi.json").json()

    assert schema["components"]["securitySchemes"]["OperatorBearer"] == {
        "type": "http",
        "description": "Shared bearer token for AgentDesk operator APIs.",
        "scheme": "bearer",
    }
    assert schema["paths"]["/api/tickets/"]["get"]["security"] == [
        {"OperatorBearer": []}
    ]
    assert "security" not in schema["paths"]["/api/webhooks/intake"]["post"]
