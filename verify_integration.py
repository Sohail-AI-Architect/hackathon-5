#!/usr/bin/env python3
"""
Offline Integration Smoke Check

Verifies configuration, imports, ORM metadata, Kafka topics, agent tools,
channel wiring, and FastAPI routes without connecting to external services.
Runtime behavior (PostgreSQL/pgvector, Kafka, HTTP) is covered by pytest and
the Docker Compose stack.

Requires DATABASE_URL and OPENROUTER_API_KEY (see .env.example).
"""

from __future__ import annotations

import sys
from typing import Callable, List, Tuple


def _utf8_stdio() -> None:
    """Avoid UnicodeEncodeError on legacy Windows consoles."""
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(encoding="utf-8", errors="replace")
        except (AttributeError, ValueError):
            pass


passed: List[str] = []
failed: List[Tuple[str, str]] = []


def check(description: str, test_func: Callable[[], None]) -> bool:
    """Run one check and record the result."""
    try:
        test_func()
        passed.append(description)
        print(f"[PASS] {description}")
        return True
    except Exception as e:
        failed.append((description, f"{type(e).__name__}: {e}"))
        print(f"[FAIL] {description}: {type(e).__name__}: {e}")
        return False


def main() -> int:
    _utf8_stdio()
    print("=" * 70)
    print("CUSTOMER SUCCESS DIGITAL FTE - OFFLINE SMOKE CHECK")
    print("=" * 70)

    print("\nConfiguration Layer")
    print("-" * 70)

    def test_config() -> None:
        from app.core.config import get_settings

        settings = get_settings()
        assert settings.APP_NAME == "Customer Success Digital FTE"
        assert settings.OPENROUTER_API_KEY
        assert settings.LLM_MODEL
        assert settings.DATABASE_URL
        assert settings.KAFKA_BOOTSTRAP_SERVERS
        assert "asyncpg" in str(settings.DATABASE_URL)

    check("Configuration loads correctly", test_config)

    print("\nDatabase Layer")
    print("-" * 70)

    def test_models_import() -> None:
        from sqlalchemy.orm import configure_mappers

        from app.models import (
            AgentMetric,
            ChannelConfig,
            Conversation,
            Customer,
            CustomerIdentifier,
            KnowledgeBase,
            Message,
            Ticket,
        )

        assert all(
            [
                Customer,
                CustomerIdentifier,
                Conversation,
                Message,
                Ticket,
                KnowledgeBase,
                ChannelConfig,
                AgentMetric,
            ]
        )
        configure_mappers()

    check("All 8 ORM models import and mappers configure", test_models_import)

    def test_metadata_tables() -> None:
        import app.models  # noqa: F401
        from app.core.database import Base

        assert len(Base.metadata.tables) == 8, sorted(Base.metadata.tables)

    check("Shared Base registers 8 tables", test_metadata_tables)

    def test_vector_type() -> None:
        from app.models.types import Vector

        v = Vector(1536)
        assert v.dimensions == 1536

    check("Vector type for pgvector", test_vector_type)

    print("\nCRUD and Event Layer")
    print("-" * 70)

    def test_crud_imports() -> None:
        from app.crud import (
            CRUDBase,
            agent_metric,
            conversation,
            customer,
            customer_identifier,
            message,
            ticket,
        )

        assert all(
            [customer, customer_identifier, conversation, message, ticket, agent_metric, CRUDBase]
        )

    check("All CRUD operations importable", test_crud_imports)

    def test_kafka_topics() -> None:
        from app.events.topics import KafkaTopics

        topics = KafkaTopics.get_all_topics()
        assert len(topics) == 4
        expected = [
            "messages.inbound",
            "messages.outbound",
            "tickets.events",
            "agent.metrics",
        ]
        assert [t.name for t in topics] == expected

    check("Kafka topics defined (4 topics)", test_kafka_topics)

    def test_event_types() -> None:
        from app.events.topics import EventTypes

        assert hasattr(EventTypes, "MESSAGE_RECEIVED")
        assert hasattr(EventTypes, "TICKET_CREATED")
        assert hasattr(EventTypes, "AGENT_METRIC_COLLECTED")

    check("Event types defined", test_event_types)

    def test_kafka_singletons() -> None:
        from app.events.kafka_consumer import kafka_consumer
        from app.events.kafka_producer import kafka_producer

        assert kafka_producer is not None
        assert kafka_consumer is not None

    check("Kafka producer/consumer singletons", test_kafka_singletons)

    print("\nAI Agent and Intelligence Layer")
    print("-" * 70)

    def test_agent_import() -> None:
        from app.agent.agent import agent

        assert agent is not None
        assert hasattr(agent, "process_message")

    check("Agent singleton importable", test_agent_import)

    def test_tools_import() -> None:
        from app.agent.tools import TOOLS_DEFINITION, execute_tool

        assert isinstance(TOOLS_DEFINITION, list)
        assert len(TOOLS_DEFINITION) == 4
        names = {t["function"]["name"] for t in TOOLS_DEFINITION}
        assert names == {
            "search_knowledge_base",
            "get_customer_context",
            "create_ticket",
            "update_ticket",
        }
        assert callable(execute_tool)

    check("All 4 agent tools registered", test_tools_import)

    def test_worker_dispatcher() -> None:
        from app.agent.worker import AgentWorker
        from app.agent.worker import main as worker_main
        from app.channels.dispatcher import MessageDispatcher
        from app.channels.dispatcher import main as dispatcher_main

        assert AgentWorker is not None and worker_main is not None
        assert MessageDispatcher is not None and dispatcher_main is not None

    check("Worker and dispatcher importable", test_worker_dispatcher)

    def test_intelligence() -> None:
        from app.intelligence.embeddings import embedding_service
        from app.intelligence.kb_initializer import SAMPLE_ARTICLES
        from app.intelligence.kb_initializer import main as kb_main

        assert embedding_service is not None
        assert embedding_service.dimensions == 1536
        assert len(SAMPLE_ARTICLES) == 5
        assert kb_main is not None

    check("Embedding service and knowledge base seeder", test_intelligence)

    print("\nChannel Integrations")
    print("-" * 70)

    def test_channel_models_and_security() -> None:
        from app.channels.models import (
            GmailWebhookPayload,
            InboundMessage,
            OutboundMessage,
            WebFormPayload,
            WhatsAppWebhookPayload,
        )
        from app.channels.security import compute_twilio_signature, verify_twilio_signature

        assert all(
            [
                InboundMessage,
                OutboundMessage,
                WhatsAppWebhookPayload,
                GmailWebhookPayload,
                WebFormPayload,
            ]
        )
        sig = compute_twilio_signature("token", "https://example.test/hook", {"A": "1"})
        assert verify_twilio_signature("token", "https://example.test/hook", {"A": "1"}, sig)

    check("Channel models and Twilio signature helper", test_channel_models_and_security)

    def test_channel_services() -> None:
        from app.channels.dispatcher import MessageDispatcher
        from app.channels.gmail_sender import GmailSender
        from app.channels.normalizer import normalizer
        from app.channels.web_sender import WebSender
        from app.channels.whatsapp_sender import WhatsAppSender

        assert normalizer is not None
        assert all([WhatsAppSender, GmailSender, WebSender, MessageDispatcher])

    check("Normalizer, senders, and dispatcher importable", test_channel_services)

    print("\nFastAPI Application")
    print("-" * 70)

    def test_main_app_routes() -> None:
        from fastapi import FastAPI

        from main import app

        assert isinstance(app, FastAPI)
        paths = {getattr(route, "path", "") for route in app.routes}
        required = {
            "/api/v1/health",
            "/api/v1/ready",
            "/api/v1/channels/support",
            "/api/v1/channels/support/form",
            "/api/v1/channels/webhooks/whatsapp",
            "/api/v1/channels/webhooks/gmail/fetch",
            "/api/v1/conversations/{conversation_id}/messages",
        }
        missing = required - paths
        assert not missing, f"Missing routes: {sorted(missing)}"
        assert "/api/v1/channels/web/support" not in paths

    check("FastAPI app exposes all documented routes", test_main_app_routes)

    print("\n" + "=" * 70)
    print("SUMMARY")
    print("=" * 70)
    print(f"Passed: {len(passed)}")
    print(f"Failed: {len(failed)}")

    if failed:
        print("\nFAILED CHECKS:")
        for desc, error in failed:
            print(f"  - {desc}: {error}")
        return 1

    print("\nOffline import/config smoke check passed.")
    print("Next steps:")
    print("  1. cp .env.example .env and set real credentials locally (never commit .env)")
    print("  2. docker compose up --build")
    print("  3. pytest -q  (and `python scripts/ci_hygiene.py`)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
