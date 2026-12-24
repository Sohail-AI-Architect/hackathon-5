"""PostgreSQL + pgvector integration tests (run when TEST_DATABASE_URL is set).

CI applies schema.sql to a pgvector/pgvector:pg16 service and sets
TEST_DATABASE_URL, so these tests exercise the real schema, ORM mappings,
normalizer persistence, views, tools, and metrics.
"""

from __future__ import annotations

import os
import uuid

import pytest
from sqlalchemy import func, select, text

from app.agent import tools as tools_module
from app.channels import normalizer as normalizer_module
from app.core.database import session_scope
from app.crud import agent_metric as agent_metric_crud
from app.crud import conversation as conversation_crud
from app.crud import message as message_crud
from app.models import (
    AgentMetric,
    ChannelConfig,
    Conversation,
    Customer,
    CustomerIdentifier,
    Message,
    Ticket,
)

pytestmark = pytest.mark.skipif(
    not os.environ.get("TEST_DATABASE_URL"),
    reason="TEST_DATABASE_URL not set; skipping PostgreSQL/pgvector integration tests",
)

TABLES_TO_TRUNCATE = (
    "agent_metrics",
    "tickets",
    "messages",
    "conversations",
    "customer_identifiers",
    "customers",
    "knowledge_base",
)


@pytest.fixture(autouse=True)
async def clean_database():
    async with session_scope() as db:
        await db.execute(
            text(
                "TRUNCATE TABLE "
                + ", ".join(TABLES_TO_TRUNCATE)
                + " RESTART IDENTITY CASCADE"
            )
        )
    yield


@pytest.fixture
def capture_kafka(monkeypatch):
    """Patch Kafka publish methods used by normalizer/tools and record calls."""
    published = {"inbound": [], "ticket_created": [], "ticket_updated": []}

    async def fake_inbound(**kwargs):
        # Verify the rows are already committed and visible to a fresh session.
        async with session_scope() as verify_db:
            message_id = kwargs["message_id"]
            row = await verify_db.get(Message, message_id if isinstance(message_id, uuid.UUID) else uuid.UUID(str(message_id)))
            assert row is not None
        published["inbound"].append(kwargs)

    async def fake_ticket_created(**kwargs):
        published["ticket_created"].append(kwargs)

    async def fake_ticket_updated(**kwargs):
        published["ticket_updated"].append(kwargs)

    monkeypatch.setattr(
        normalizer_module.kafka_producer, "publish_message_received", fake_inbound
    )
    from app.events import kafka_producer as kafka_producer_singleton

    monkeypatch.setattr(
        kafka_producer_singleton, "publish_ticket_created", fake_ticket_created
    )
    monkeypatch.setattr(
        kafka_producer_singleton, "publish_ticket_updated", fake_ticket_updated
    )
    return published


async def _send_web(normalizer, email="alice@example.com", content="Hello support"):
    return await normalizer.normalize_and_publish(
        channel="web",
        raw_payload={"email": email, "message": content},
        content=content,
        sender_info={
            "identifier_type": "email",
            "identifier_value": email,
            "name": "Alice",
            "subject": "Support request",
        },
    )


async def test_schema_seeded_channel_configs():
    async with session_scope() as db:
        result = await db.execute(select(ChannelConfig.channel_name).order_by(ChannelConfig.channel_name))
        assert list(result.scalars().all()) == ["gmail", "web", "whatsapp"]
        active = await db.execute(
            select(func.count()).select_from(ChannelConfig).where(ChannelConfig.is_active.is_(True))
        )
        assert active.scalar_one() == 3


async def test_normalizer_persists_conversation_continuity_and_publishes_after_commit(
    capture_kafka,
):
    normalizer = normalizer_module.normalizer

    first, created_first = await _send_web(normalizer, content="First question")
    assert created_first is True
    assert first.channel == "web"

    second, created_second = await _send_web(normalizer, content="Follow-up question")
    assert created_second is False
    assert second.customer_id == first.customer_id
    assert second.conversation_id == first.conversation_id

    assert len(capture_kafka["inbound"]) == 2
    assert capture_kafka["inbound"][0]["message_id"] == first.message_id

    # Simulate worker marking the conversation pending after replying.
    async with session_scope() as db:
        await conversation_crud.update_status(db, first.conversation_id, status="pending")

    third, created_third = await _send_web(normalizer, content="Third message")
    assert created_third is False
    assert third.conversation_id == first.conversation_id

    async with session_scope() as db:
        messages = await message_crud.get_by_conversation(
            db, first.conversation_id, skip=0, limit=100
        )
        assert [m.content for m in messages] == [
            "First question",
            "Follow-up question",
            "Third message",
        ]
        assert all(m.sender_type == "customer" for m in messages)
        assert all(m.sender_id == first.customer_id for m in messages)
        page = await message_crud.get_by_conversation(
            db, first.conversation_id, skip=1, limit=1
        )
        assert [m.content for m in page] == ["Follow-up question"]

        customer_count = (
            await db.execute(select(func.count()).select_from(Customer))
        ).scalar_one()
        assert customer_count == 1
        conv_count = (
            await db.execute(select(func.count()).select_from(Conversation))
        ).scalar_one()
        assert conv_count == 1


async def test_normalizer_links_customer_across_channels(capture_kafka):
    normalizer = normalizer_module.normalizer
    web_msg, _ = await _send_web(normalizer, email="shared@example.com", content="From web")

    gmail_msg, created = await normalizer.normalize_and_publish(
        channel="gmail",
        raw_payload={"gmail_id": "g-1"},
        content="From gmail",
        sender_info={
            "identifier_type": "email",
            "identifier_value": "shared@example.com",
            "name": "Shared User",
            "subject": "Email follow-up",
        },
        message_id="gmail-message-1",
    )
    assert created is False
    assert gmail_msg.customer_id == web_msg.customer_id
    assert gmail_msg.conversation_id != web_msg.conversation_id

    async with session_scope() as db:
        identifiers = (
            await db.execute(
                select(CustomerIdentifier).where(
                    CustomerIdentifier.customer_id == web_msg.customer_id
                )
            )
        ).scalars().all()
        channels = sorted(i.channel for i in identifiers)
        assert channels == ["gmail", "web"]
        assert all(i.is_primary for i in identifiers)
        convs = (
            await db.execute(
                select(Conversation).where(Conversation.customer_id == web_msg.customer_id)
            )
        ).scalars().all()
        assert len(convs) == 2


async def test_schema_active_conversations_view(capture_kafka):
    normalizer = normalizer_module.normalizer
    inbound, _ = await _send_web(normalizer, content="Latest message body")

    async with session_scope() as db:
        row = (
            await db.execute(
                text(
                    "SELECT id, latest_message FROM active_conversations WHERE id = :cid"
                ),
                {"cid": inbound.conversation_id},
            )
        ).one_or_none()
        assert row is not None
        assert row.latest_message == "Latest message body"
        await conversation_crud.update_status(db, inbound.conversation_id, status="pending")

    async with session_scope() as db:
        row = (
            await db.execute(
                text("SELECT id FROM active_conversations WHERE id = :cid"),
                {"cid": inbound.conversation_id},
            )
        ).one_or_none()
        assert row is None


async def test_tools_create_and_update_ticket_survive_kafka_failure(monkeypatch):
    published = []

    async def fake_inbound(**_kwargs):
        published.append("inbound")

    async def failing_ticket_publish(**_kwargs):
        raise RuntimeError("kafka unavailable")

    from app.events import kafka_producer as kafka_producer_singleton

    monkeypatch.setattr(
        normalizer_module.kafka_producer, "publish_message_received", fake_inbound
    )
    monkeypatch.setattr(
        kafka_producer_singleton, "publish_ticket_created", failing_ticket_publish
    )
    monkeypatch.setattr(
        kafka_producer_singleton, "publish_ticket_updated", failing_ticket_publish
    )

    normalizer = normalizer_module.normalizer
    inbound, _ = await _send_web(normalizer, content="My integration is broken")

    created = await tools_module.create_ticket(
        conversation_id=inbound.conversation_id,
        customer_id=inbound.customer_id,
        priority="high",
        reason="Integration failure",
    )
    assert created["success"] is True
    ticket_id = uuid.UUID(created["ticket_id"])
    assert created["status"] == "open"

    async with session_scope() as db:
        ticket_row = await db.get(Ticket, ticket_id)
        assert ticket_row is not None
        assert ticket_row.priority == "high"
        assert ticket_row.sla_deadline is not None
        conv = await db.get(Conversation, inbound.conversation_id)
        assert conv.status == "escalated"

    updated = await tools_module.update_ticket(ticket_id=ticket_id, status="resolved")
    assert updated["success"] is True
    assert updated["status"] == "resolved"

    async with session_scope() as db:
        ticket_row = await db.get(Ticket, ticket_id)
        assert ticket_row.status == "resolved"
        assert ticket_row.resolved_at is not None


async def test_search_knowledge_base_uses_pgvector(monkeypatch):
    vector = [0.1] * 1536
    embedded_queries = []

    async def fake_embedding(text):
        embedded_queries.append(text)
        return vector

    monkeypatch.setattr(
        tools_module.embedding_service, "generate_embedding", fake_embedding
    )

    async with session_scope() as db:
        await db.execute(
            text(
                """
                INSERT INTO knowledge_base (title, content, category, tags, embedding, is_active, version)
                VALUES (
                    :title, :content, :category,
                    CAST(:tags AS text[]),
                    CAST(:embedding AS vector),
                    TRUE, 1
                )
                """
            ),
            {
                "title": "Reset Your Password",
                "content": "Open Settings and choose Forgot Password.",
                "category": "account",
                "tags": "{password,account}",
                "embedding": "[" + ",".join(str(v) for v in vector) + "]",
            },
        )

    result = await tools_module.search_knowledge_base(
        query="reset password", category="account", limit=5
    )
    assert embedded_queries == ["reset password"]
    assert result["success"] is True
    assert result["method"] == "vector_similarity"
    assert result["count"] == 1
    assert result["results"][0]["title"] == "Reset Your Password"
    assert result["results"][0]["similarity_score"] >= 0.99

    # Category mismatch yields no results and falls back to empty text search.
    fallback = await tools_module.search_knowledge_base(
        query="nonexistent-term-xyz", category="billing", limit=5
    )
    assert fallback["success"] is True
    assert fallback["count"] == 0


async def test_agent_metric_persistence_and_stats(capture_kafka):
    normalizer = normalizer_module.normalizer
    inbound, _ = await _send_web(normalizer, content="Need help")

    async with session_scope() as db:
        metric = await agent_metric_crud.create_metric(
            db,
            conversation_id=inbound.conversation_id,
            message_id=inbound.message_id,
            agent_type="openai",
            tokens_used=120,
            prompt_tokens=80,
            completion_tokens=40,
            latency_ms=250,
            confidence_score=0.85,
            model_used="test/model",
            tool_calls=1,
        )
        assert metric.id is not None

    async with session_scope() as db:
        rows = (
            await db.execute(
                select(AgentMetric).where(
                    AgentMetric.conversation_id == inbound.conversation_id
                )
            )
        ).scalars().all()
        assert len(rows) == 1
        assert rows[0].confidence_score == pytest.approx(0.85)
        stats = await agent_metric_crud.get_agent_stats(
            db, agent_type="openai", hours=24
        )
        assert stats["total_calls"] == 1
        assert stats["total_tokens"] == 120
        assert stats["total_tool_calls"] == 1
        assert stats["total_errors"] == 0
        assert stats["avg_confidence"] == pytest.approx(0.85)


async def test_duplicate_primary_identifier_is_rejected_by_schema(capture_kafka):
    normalizer = normalizer_module.normalizer
    msg, _ = await _send_web(normalizer, email="dupe@example.com", content="Hello")

    async with session_scope() as db:
        db.add(
            CustomerIdentifier(
                customer_id=msg.customer_id,
                identifier_type="email",
                identifier_value="dupe@example.com",
                channel="web",
                is_primary=True,
            )
        )
        with pytest.raises(Exception):
            await db.flush()
        await db.rollback()

    async with session_scope() as db:
        identifiers = (
            await db.execute(select(CustomerIdentifier))
        ).scalars().all()
        assert len(identifiers) == 1
