"""Channel endpoint tests: web form, WhatsApp webhook, and Gmail helpers."""

from __future__ import annotations

import uuid

from app.channels import gmail as gmail_module
from app.channels import security
from app.channels import web as web_module
from app.channels import whatsapp as whatsapp_module
from app.channels.models import InboundMessage
from app.core.config import settings

WHATSAPP_URL = "http://testserver/api/v1/channels/webhooks/whatsapp"


def _fake_inbound(conversation_id=None, **overrides):
    conversation_id = conversation_id or uuid.uuid4()
    payload = dict(
        message_id=uuid.uuid4(),
        conversation_id=conversation_id,
        customer_id=uuid.uuid4(),
        channel="web",
        content="Hello",
        message_type="text",
        sender_type="customer",
        channel_message_id=None,
        raw_payload={},
        metadata={},
    )
    payload.update(overrides)
    return InboundMessage(**payload)


async def test_web_support_form_success(client, monkeypatch):
    conversation_id = uuid.uuid4()
    calls = {}

    async def fake_normalize(**kwargs):
        calls.update(kwargs)
        return _fake_inbound(conversation_id, channel="web"), True

    monkeypatch.setattr(web_module.normalizer, "normalize_and_publish", fake_normalize)

    response = await client.post(
        "/api/v1/channels/support",
        json={
            "email": "customer@example.com",
            "name": "Jane Doe",
            "subject": "Password help",
            "message": "How do I reset my password?",
            "priority": "high",
        },
    )
    assert response.status_code == 200
    body = response.json()
    assert body["success"] is True
    assert body["conversation_id"] == str(conversation_id)
    assert calls["channel"] == "web"
    assert calls["sender_info"]["identifier_type"] == "email"
    assert calls["sender_info"]["identifier_value"] == "customer@example.com"
    assert calls["content"] == "How do I reset my password?"


async def test_web_support_form_validation_and_error_handling(client, monkeypatch):
    invalid = await client.post(
        "/api/v1/channels/support",
        json={"email": "not-an-email", "name": "Jane", "subject": "Hi", "message": "Hello"},
    )
    assert invalid.status_code == 422

    async def value_error(**_kwargs):
        raise ValueError("Active channel config not found for web")

    monkeypatch.setattr(web_module.normalizer, "normalize_and_publish", value_error)
    bad_request = await client.post(
        "/api/v1/channels/support",
        json={
            "email": "customer@example.com",
            "name": "Jane",
            "subject": "Hi",
            "message": "Hello",
        },
    )
    assert bad_request.status_code == 400

    async def crash(**_kwargs):
        raise RuntimeError("internal secret detail")

    monkeypatch.setattr(web_module.normalizer, "normalize_and_publish", crash)
    failure = await client.post(
        "/api/v1/channels/support",
        json={
            "email": "customer@example.com",
            "name": "Jane",
            "subject": "Hi",
            "message": "Hello",
        },
    )
    assert failure.status_code == 500
    assert failure.json()["detail"] == "Failed to process support request"
    assert "internal secret detail" not in failure.text


async def test_web_support_form_html_points_at_json_endpoint(client):
    response = await client.get("/api/v1/channels/support/form")
    assert response.status_code == 200
    assert "/api/v1/channels/support" in response.text
    assert "text/html" in response.headers["content-type"]


def _signed_payload(payload: dict, token: str | None = None):
    token = token if token is not None else settings.TWILIO_AUTH_TOKEN
    return {
        "X-Twilio-Signature": security.compute_twilio_signature(token, WHATSAPP_URL, payload)
    }


async def test_twilio_signature_compute_and_verify():
    token = "test-twilio-auth-token"
    url = "https://example.test/webhook"
    params = {"B": "two", "A": "one", "MessageSid": "SM123"}
    signature = security.compute_twilio_signature(token, url, params)
    assert security.verify_twilio_signature(token, url, params, signature)
    assert not security.verify_twilio_signature("wrong-token", url, params, signature)
    assert not security.verify_twilio_signature(token, url, {"A": "tampered"}, signature)
    assert not security.verify_twilio_signature(token, url, params, None)
    assert not security.verify_twilio_signature("", url, params, signature)


async def test_whatsapp_webhook_valid_signature_persists_message(client, monkeypatch):
    payload = {
        "MessageSid": "SM1234567890",
        "From": "whatsapp:+15551234567",
        "To": "whatsapp:+14155238886",
        "Body": "I need help with my account",
        "NumMedia": "0",
    }
    calls = {}

    async def fake_normalize(**kwargs):
        calls.update(kwargs)
        return _fake_inbound(channel="whatsapp"), True

    monkeypatch.setattr(
        whatsapp_module.normalizer, "normalize_and_publish", fake_normalize
    )

    response = await client.post(
        "/api/v1/channels/webhooks/whatsapp",
        data=payload,
        headers=_signed_payload(payload),
    )
    assert response.status_code == 200
    assert response.text == ""
    assert calls["channel"] == "whatsapp"
    assert calls["sender_info"]["identifier_value"] == "+15551234567"
    assert calls["sender_info"]["identifier_type"] == "phone"
    assert calls["message_id"] == "SM1234567890"
    assert calls["message_type"] == "text"
    assert calls["content"] == "I need help with my account"


async def test_whatsapp_webhook_media_marks_image(client, monkeypatch):
    payload = {
        "MessageSid": "SM999",
        "From": "whatsapp:+15550001111",
        "To": "whatsapp:+14155238886",
        "Body": "",
        "NumMedia": "1",
        "MediaUrl0": "https://example.test/media.jpg",
    }
    calls = {}

    async def fake_normalize(**kwargs):
        calls.update(kwargs)
        return _fake_inbound(channel="whatsapp"), False

    monkeypatch.setattr(
        whatsapp_module.normalizer, "normalize_and_publish", fake_normalize
    )
    response = await client.post(
        "/api/v1/channels/webhooks/whatsapp",
        data=payload,
        headers=_signed_payload(payload),
    )
    assert response.status_code == 200
    assert calls["message_type"] == "image"


async def test_whatsapp_webhook_rejects_missing_or_bad_signature(client, monkeypatch):
    called = False

    async def fake_normalize(**_kwargs):
        nonlocal called
        called = True
        return _fake_inbound(channel="whatsapp"), True

    monkeypatch.setattr(
        whatsapp_module.normalizer, "normalize_and_publish", fake_normalize
    )
    payload = {
        "MessageSid": "SM123",
        "From": "whatsapp:+15551234567",
        "To": "whatsapp:+14155238886",
        "Body": "Hello",
    }
    missing = await client.post("/api/v1/channels/webhooks/whatsapp", data=payload)
    assert missing.status_code == 403
    bad = await client.post(
        "/api/v1/channels/webhooks/whatsapp",
        data=payload,
        headers={"X-Twilio-Signature": "invalid-signature"},
    )
    assert bad.status_code == 403
    assert called is False


async def test_whatsapp_webhook_requires_configured_token(client, monkeypatch):
    monkeypatch.setattr(settings, "TWILIO_AUTH_TOKEN", None)
    payload = {
        "MessageSid": "SM123",
        "From": "whatsapp:+15551234567",
        "To": "whatsapp:+14155238886",
        "Body": "Hello",
    }
    response = await client.post(
        "/api/v1/channels/webhooks/whatsapp",
        data=payload,
        headers={"X-Twilio-Signature": "whatever"},
    )
    assert response.status_code == 503
    assert response.json()["detail"] == "WhatsApp webhook is not configured"


async def test_whatsapp_webhook_validates_required_fields(client):
    payload = {"MessageSid": "SM123", "From": "whatsapp:+15551234567"}
    response = await client.post(
        "/api/v1/channels/webhooks/whatsapp",
        data=payload,
        headers=_signed_payload(payload),
    )
    assert response.status_code == 400
    assert "Missing required field" in response.json()["detail"]


async def test_whatsapp_get_verification_echoes_challenge(client):
    response = await client.get(
        "/api/v1/channels/webhooks/whatsapp", params={"Challenge": "abc123"}
    )
    assert response.status_code == 200
    assert response.text == "abc123"

    plain = await client.get("/api/v1/channels/webhooks/whatsapp")
    assert plain.status_code == 200
    assert plain.text == "OK"


def test_gmail_header_helpers():
    assert gmail_module._extract_email("Jane Doe <jane@example.com>") == "jane@example.com"
    assert gmail_module._extract_email(" plain@example.com ") == "plain@example.com"
    assert gmail_module._extract_name("Jane Doe <jane@example.com>") == "Jane Doe"
    assert gmail_module._extract_name('"Jane Doe" <jane@example.com>') == "Jane Doe"
    assert gmail_module._extract_name("jane@example.com") is None


def test_gmail_message_parsing_plain_and_html():
    import base64

    plain = base64.urlsafe_b64encode(b"Hello plain body").decode("ascii").rstrip("=")
    message = {
        "id": "gmail-1",
        "threadId": "thread-1",
        "snippet": "Hello plain body",
        "labelIds": ["UNREAD", "INBOX"],
        "payload": {
            "mimeType": "multipart/alternative",
            "headers": [
                {"name": "From", "value": "Jane <jane@example.com>"},
                {"name": "Subject", "value": "Password reset"},
                {"name": "Date", "value": "Wed, 1 Jan 2026 10:00:00 +0000"},
            ],
            "parts": [
                {"mimeType": "text/plain", "body": {"data": plain}},
            ],
        },
    }
    service = gmail_module.GmailService()
    parsed = service._parse_message(message)
    assert parsed["gmail_id"] == "gmail-1"
    assert parsed["from"] == "Jane <jane@example.com>"
    assert parsed["subject"] == "Password reset"
    assert parsed["body"] == "Hello plain body"
    assert parsed["has_attachment"] is False

    html_data = base64.urlsafe_b64encode(b"<p>Hello&nbsp;<b>HTML</b></p>").decode("ascii")
    html_payload = {"mimeType": "text/html", "body": {"data": html_data}}
    assert service._extract_body(html_payload) == "Hello HTML"
    assert service._has_attachments(
        {"parts": [{"filename": "invoice.pdf"}]}
    ) is True


def test_load_gmail_credentials_returns_none_for_missing_file(tmp_path):
    assert gmail_module.load_gmail_credentials(str(tmp_path / "missing.json")) is None


async def test_gmail_fetch_route_processes_unread_messages(client, monkeypatch):
    calls = []

    async def fake_fetch(max_results=10):
        calls.append(("fetch", max_results))
        return [{"id": "gmail-1"}]

    async def fake_details(message_id):
        calls.append(("details", message_id))
        return {
            "gmail_id": "gmail-1",
            "from": "Jane Doe <jane@example.com>",
            "subject": "Password Help",
            "body": "How do I reset my password?",
        }

    async def fake_mark_read(message_id):
        calls.append(("mark_read", message_id))
        return True

    async def fake_normalize(**kwargs):
        calls.append(("normalize", kwargs))
        return _fake_inbound(channel="gmail"), True

    monkeypatch.setattr(gmail_module.gmail_service, "fetch_unread_messages", fake_fetch)
    monkeypatch.setattr(gmail_module.gmail_service, "get_message_details", fake_details)
    monkeypatch.setattr(gmail_module.gmail_service, "mark_as_read", fake_mark_read)
    monkeypatch.setattr(gmail_module.normalizer, "normalize_and_publish", fake_normalize)

    response = await client.post("/api/v1/channels/webhooks/gmail/fetch?limit=3")
    assert response.status_code == 200
    assert response.json() == {
        "status": "completed",
        "fetched": 1,
        "processed": 1,
        "errors": 0,
    }
    assert ("fetch", 3) in calls
    normalize_call = [c[1] for c in calls if c[0] == "normalize"][0]
    assert normalize_call["channel"] == "gmail"
    assert normalize_call["sender_info"]["identifier_value"] == "jane@example.com"
    assert normalize_call["message_id"] == "gmail-1"
    assert ("mark_read", "gmail-1") in calls
