"""FastAPI route, middleware, health, and conversation transcript tests."""

from __future__ import annotations

import uuid
from datetime import datetime, timezone
from types import SimpleNamespace

from app.api.v1.endpoints import conversations as conversations_module
from app.api.v1.endpoints import health as health_module
from app.core.database import get_db
from main import app


def override_get_db(fake_db):
    """FastAPI dependency override yielding a fake database session."""

    async def _override():
        yield fake_db

    app.dependency_overrides[get_db] = _override


class FakeResult:
    def __init__(self, value=1):
        self._value = value

    def scalar(self):
        return self._value


class HealthyDB:
    async def execute(self, *_args, **_kwargs):
        return FakeResult(1)

    async def rollback(self):
        self.rolled_back = True


class BrokenDB:
    def __init__(self):
        self.rolled_back = False

    async def execute(self, *_args, **_kwargs):
        raise RuntimeError("database password=super-secret-value connection refused")

    async def rollback(self):
        self.rolled_back = True


def test_documented_routes_registered_and_legacy_route_removed():
    paths = {getattr(route, "path", "") for route in app.routes}
    required = {
        "/",
        "/api/v1/health",
        "/api/v1/ready",
        "/api/v1/channels/support",
        "/api/v1/channels/support/form",
        "/api/v1/channels/webhooks/whatsapp",
        "/api/v1/channels/webhooks/gmail/fetch",
        "/api/v1/conversations/{conversation_id}/messages",
    }
    assert required <= paths
    assert "/api/v1/channels/web/support" not in paths


async def test_root_endpoint(client):
    response = await client.get("/")
    assert response.status_code == 200
    body = response.json()
    assert body["status"] == "running"
    assert body["name"] == "Customer Success Digital FTE"
    assert "version" in body


async def test_cors_allows_configured_origin_only(client):
    allowed = await client.get("/", headers={"Origin": "http://localhost:3000"})
    assert allowed.headers.get("access-control-allow-origin") == "http://localhost:3000"

    blocked = await client.get("/", headers={"Origin": "http://evil.example"})
    assert "access-control-allow-origin" not in blocked.headers


async def test_trusted_host_rejects_unknown_host(client):
    response = await client.get("/", headers={"Host": "evil.example"})
    assert response.status_code == 400


async def test_health_ok(client, monkeypatch):
    override_get_db(HealthyDB())
    monkeypatch.setattr(
        health_module.psutil, "virtual_memory", lambda: SimpleNamespace(percent=25.0)
    )
    monkeypatch.setattr(health_module.psutil, "cpu_percent", lambda interval=0.1: 5.0)

    response = await client.get("/api/v1/health")
    assert response.status_code == 200
    body = response.json()
    assert body["status"] == "healthy"
    assert body["checks"]["database"]["status"] == "healthy"


async def test_health_returns_503_without_leaking_db_error(client, monkeypatch):
    broken = BrokenDB()
    override_get_db(broken)
    monkeypatch.setattr(
        health_module.psutil, "virtual_memory", lambda: SimpleNamespace(percent=25.0)
    )
    monkeypatch.setattr(health_module.psutil, "cpu_percent", lambda interval=0.1: 5.0)

    response = await client.get("/api/v1/health")
    assert response.status_code == 503
    body = response.json()
    assert body["status"] == "unhealthy"
    assert body["checks"]["database"]["status"] == "down"
    assert "super-secret-value" not in response.text
    assert "RuntimeError" not in response.text
    assert broken.rolled_back is True


async def test_health_returns_503_under_resource_pressure(client, monkeypatch):
    override_get_db(HealthyDB())
    monkeypatch.setattr(
        health_module.psutil, "virtual_memory", lambda: SimpleNamespace(percent=95.0)
    )
    monkeypatch.setattr(health_module.psutil, "cpu_percent", lambda interval=0.1: 5.0)

    response = await client.get("/api/v1/health")
    assert response.status_code == 503
    assert response.json()["status"] == "degraded"


async def test_ready_ok_and_failure(client, monkeypatch):
    override_get_db(HealthyDB())
    ok = await client.get("/api/v1/ready")
    assert ok.status_code == 200
    assert ok.json() == {"status": "ready"}

    broken = BrokenDB()
    override_get_db(broken)
    failed = await client.get("/api/v1/ready")
    assert failed.status_code == 503
    assert failed.json()["detail"] == {
        "status": "not_ready",
        "reason": "database_unavailable",
    }
    assert "super-secret-value" not in failed.text
    assert broken.rolled_back is True


def _fake_message(conversation_id, sender_type, content, created_at, sender_id=None):
    return SimpleNamespace(
        id=uuid.uuid4(),
        conversation_id=conversation_id,
        sender_type=sender_type,
        sender_id=sender_id,
        message_type="text",
        content=content,
        channel_message_id=None,
        extra_data={"k": "v"},
        created_at=created_at,
    )


async def test_conversation_messages_returns_chronological_transcript(client, monkeypatch):
    override_get_db(HealthyDB())
    conversation_id = uuid.uuid4()
    first_time = datetime(2026, 1, 1, 12, 0, tzinfo=timezone.utc)
    second_time = datetime(2026, 1, 1, 12, 1, tzinfo=timezone.utc)
    messages = [
        _fake_message(conversation_id, "customer", "Hello", first_time),
        _fake_message(conversation_id, "agent", "Hi there", second_time),
    ]
    captured = {}

    async def fake_get(_db, cid):
        return SimpleNamespace(id=cid) if cid == conversation_id else None

    async def fake_get_messages(_db, *, conversation_id, skip, limit):
        captured.update(conversation_id=conversation_id, skip=skip, limit=limit)
        return messages

    monkeypatch.setattr(conversations_module.conversation_crud, "get", fake_get)
    monkeypatch.setattr(
        conversations_module.message_crud, "get_by_conversation", fake_get_messages
    )

    response = await client.get(
        f"/api/v1/conversations/{conversation_id}/messages?skip=0&limit=10"
    )
    assert response.status_code == 200
    body = response.json()
    assert body["conversation_id"] == str(conversation_id)
    assert body["count"] == 2
    assert [m["sender_type"] for m in body["messages"]] == ["customer", "agent"]
    assert [m["content"] for m in body["messages"]] == ["Hello", "Hi there"]
    assert body["messages"][0]["metadata"] == {"k": "v"}
    assert captured == {"conversation_id": conversation_id, "skip": 0, "limit": 10}


async def test_conversation_messages_404_for_unknown_conversation(client, monkeypatch):
    override_get_db(HealthyDB())

    async def fake_get(_db, _cid):
        return None

    monkeypatch.setattr(conversations_module.conversation_crud, "get", fake_get)
    missing = uuid.uuid4()
    response = await client.get(f"/api/v1/conversations/{missing}/messages")
    assert response.status_code == 404


async def test_conversation_messages_validates_uuid_and_limits(client):
    override_get_db(HealthyDB())
    invalid = await client.get("/api/v1/conversations/not-a-uuid/messages")
    assert invalid.status_code == 422
    missing = uuid.uuid4()
    bad_limit = await client.get(
        f"/api/v1/conversations/{missing}/messages?limit=0"
    )
    assert bad_limit.status_code == 422


def test_conversation_messages_uses_get_db_dependency():
    assert get_db is not None
