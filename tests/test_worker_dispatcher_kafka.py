"""Worker/dispatcher handler tests and Kafka wrapper tests (no broker needed)."""

from __future__ import annotations

import importlib
import uuid
from contextlib import asynccontextmanager
from types import SimpleNamespace

from app.agent import worker as worker_module
from app.agent.worker import AgentWorker
from app.channels.dispatcher import MessageDispatcher
from app.events.kafka_producer import KafkaProducer
from app.events.topics import EventTypes, KafkaTopics

# Import the module explicitly: ``app.events`` re-exports a singleton named
# ``kafka_consumer`` that shadows the submodule on attribute access.
consumer_module = importlib.import_module("app.events.kafka_consumer")


class FakeProducer:
    def __init__(self):
        self.started = False
        self.stopped = False
        self.published = []

    async def start(self):
        self.started = True

    async def stop(self):
        self.stopped = True

    async def publish(self, **kwargs):
        self.published.append(kwargs)


class FakeConsumer:
    def __init__(self):
        self.handlers = {}

    def handler(self, topic):
        def decorator(func):
            self.handlers.setdefault(topic.name, []).append(func)
            return func

        return decorator


class FakeAgent:
    def __init__(self, result):
        self.result = result
        self.calls = []

    async def process_message(self, **kwargs):
        self.calls.append(kwargs)
        return self.result


def _inbound_event(conversation_id, customer_id, message_id):
    return {
        "event_type": EventTypes.MESSAGE_RECEIVED,
        "payload": {
            "conversation_id": str(conversation_id),
            "customer_id": str(customer_id),
            "message_id": str(message_id),
            "content": "How do I reset my password?",
            "channel": "web",
        },
    }


async def test_worker_consumes_inbound_and_publishes_outbound(monkeypatch):
    fake_consumer = FakeConsumer()
    fake_producer = FakeProducer()
    fake_agent = FakeAgent(
        {"success": True, "response": "Use the reset link.", "latency_ms": 12, "tool_calls": 1}
    )
    worker = AgentWorker(
        consumer=fake_consumer, producer=fake_producer, agent=fake_agent
    )
    saved = []
    pending = []

    async def fake_save(**kwargs):
        saved.append(kwargs)

    async def fake_pending(conversation_id):
        pending.append(conversation_id)

    monkeypatch.setattr(worker, "_save_agent_response", fake_save)
    monkeypatch.setattr(worker, "_mark_conversation_pending", fake_pending)
    worker._register_handlers()

    conversation_id = uuid.uuid4()
    customer_id = uuid.uuid4()
    message_id = uuid.uuid4()
    handler = fake_consumer.handlers[KafkaTopics.MESSAGES_INBOUND.name][0]
    await handler(_inbound_event(conversation_id, customer_id, message_id), conversation_id)

    assert fake_agent.calls == [
        {
            "conversation_id": conversation_id,
            "customer_id": customer_id,
            "message_content": "How do I reset my password?",
            "message_id": message_id,
        }
    ]
    assert saved == [
        {
            "conversation_id": conversation_id,
            "content": "Use the reset link.",
            "agent_type": "openai",
        }
    ]
    assert pending == [conversation_id]
    assert len(fake_producer.published) == 1
    event = fake_producer.published[0]
    assert event["topic"] == KafkaTopics.MESSAGES_OUTBOUND
    assert event["event_type"] == EventTypes.MESSAGE_SENT
    assert event["key"] == conversation_id
    assert event["payload"]["content"] == "Use the reset link."
    assert event["payload"]["channel"] == "web"
    assert event["payload"]["customer_id"] == str(customer_id)
    assert event["payload"]["original_message_id"] == str(message_id)


async def test_worker_still_replies_with_fallback_when_agent_fails(monkeypatch):
    fake_consumer = FakeConsumer()
    fake_producer = FakeProducer()
    fake_agent = FakeAgent(
        {
            "success": False,
            "error": "provider down",
            "response": "I'm experiencing technical difficulties. Please try again or contact support.",
        }
    )
    worker = AgentWorker(
        consumer=fake_consumer, producer=fake_producer, agent=fake_agent
    )
    saved = []

    async def fake_save(**kwargs):
        saved.append(kwargs)

    async def fake_pending(_conversation_id):
        return None

    monkeypatch.setattr(worker, "_save_agent_response", fake_save)
    monkeypatch.setattr(worker, "_mark_conversation_pending", fake_pending)
    worker._register_handlers()

    conversation_id = uuid.uuid4()
    handler = fake_consumer.handlers[KafkaTopics.MESSAGES_INBOUND.name][0]
    await handler(
        _inbound_event(conversation_id, uuid.uuid4(), uuid.uuid4()), conversation_id
    )
    assert "technical difficulties" in saved[0]["content"]
    assert len(fake_producer.published) == 1


async def test_worker_ignores_unexpected_event_type(monkeypatch):
    fake_consumer = FakeConsumer()
    fake_producer = FakeProducer()
    fake_agent = FakeAgent({"success": True, "response": "x", "latency_ms": 1, "tool_calls": 0})
    worker = AgentWorker(
        consumer=fake_consumer, producer=fake_producer, agent=fake_agent
    )
    worker._register_handlers()
    handler = fake_consumer.handlers[KafkaTopics.MESSAGES_INBOUND.name][0]
    await handler({"event_type": "other.event", "payload": {}}, uuid.uuid4())
    assert fake_agent.calls == []
    assert fake_producer.published == []


@asynccontextmanager
async def _fake_scope():
    yield SimpleNamespace()


async def test_mark_pending_only_transitions_active_conversations(monkeypatch):
    monkeypatch.setattr(worker_module, "session_scope", _fake_scope)
    updates = []

    async def fake_update(_db, conversation_id, status):
        updates.append((conversation_id, status))

    monkeypatch.setattr(worker_module.conversation_crud, "update_status", fake_update)
    worker = AgentWorker(
        consumer=FakeConsumer(), producer=FakeProducer(), agent=FakeAgent({})
    )

    active_id = uuid.uuid4()
    escalated_id = uuid.uuid4()
    statuses = {active_id: "active", escalated_id: "escalated"}

    async def fake_get(_db, cid):
        if cid in statuses:
            return SimpleNamespace(id=cid, status=statuses[cid])
        return None

    monkeypatch.setattr(worker_module.conversation_crud, "get", fake_get)

    await worker._mark_conversation_pending(active_id)
    await worker._mark_conversation_pending(escalated_id)
    await worker._mark_conversation_pending(uuid.uuid4())

    assert updates == [(active_id, "pending")]


async def test_dispatcher_routes_outbound_to_channel_sender():
    fake_consumer = FakeConsumer()
    sent = []

    class FakeSender:
        async def send(self, outbound_msg):
            sent.append(outbound_msg)
            return True

    dispatcher = MessageDispatcher(
        consumer=fake_consumer, senders={"web": FakeSender()}
    )
    dispatcher._register_handler()
    conversation_id = uuid.uuid4()
    customer_id = uuid.uuid4()
    event = {
        "event_type": EventTypes.MESSAGE_SENT,
        "payload": {
            "conversation_id": str(conversation_id),
            "customer_id": str(customer_id),
            "channel": "web",
            "content": "Your reply is ready",
            "message_type": "text",
            "sender_type": "agent",
        },
    }
    handler = fake_consumer.handlers[KafkaTopics.MESSAGES_OUTBOUND.name][0]
    await handler(event, conversation_id)
    assert len(sent) == 1
    assert sent[0].conversation_id == conversation_id
    assert sent[0].content == "Your reply is ready"

    # Unknown channels are ignored safely.
    await handler({**event, "payload": {**event["payload"], "channel": "unknown"}}, conversation_id)
    assert len(sent) == 1


async def test_dispatcher_ignores_unexpected_event_type():
    fake_consumer = FakeConsumer()
    sent = []

    class FakeSender:
        async def send(self, outbound_msg):
            sent.append(outbound_msg)
            return True

    dispatcher = MessageDispatcher(
        consumer=fake_consumer, senders={"web": FakeSender()}
    )
    dispatcher._register_handler()
    handler = fake_consumer.handlers[KafkaTopics.MESSAGES_OUTBOUND.name][0]
    await handler({"event_type": "other", "payload": {}}, uuid.uuid4())
    assert sent == []


async def test_kafka_producer_requires_start_and_publishes_domain_event():
    producer = KafkaProducer()
    try:
        await producer.publish(
            topic=KafkaTopics.MESSAGES_INBOUND,
            event_type=EventTypes.MESSAGE_RECEIVED,
            payload={},
        )
        raise AssertionError("Expected RuntimeError before start")
    except RuntimeError:
        pass

    calls = []

    class FakeAIOKafkaProducer:
        def __init__(self):
            self.stopped = False

        async def send_and_wait(self, topic, key=None, value=None):
            calls.append({"topic": topic, "key": key, "value": value})

        async def stop(self):
            self.stopped = True

    producer._producer = FakeAIOKafkaProducer()
    conversation_id = uuid.uuid4()
    message_id = uuid.uuid4()
    customer_id = uuid.uuid4()
    await producer.publish_message_received(
        message_id=message_id,
        conversation_id=conversation_id,
        customer_id=customer_id,
        channel="web",
        content="Hello",
    )
    assert len(calls) == 1
    call = calls[0]
    assert call["topic"] == KafkaTopics.MESSAGES_INBOUND.name
    assert call["key"] == conversation_id
    assert call["value"]["event_type"] == EventTypes.MESSAGE_RECEIVED
    assert call["value"]["payload"]["message_id"] == str(message_id)
    assert call["value"]["payload"]["conversation_id"] == str(conversation_id)
    assert call["value"]["payload"]["content"] == "Hello"
    assert "event_id" in call["value"]
    assert "timestamp" in call["value"]

    await producer.stop()
    assert producer._producer is None


async def test_kafka_consumer_registers_handlers_and_guards_lifecycle():
    consumer = consumer_module.KafkaConsumer(group_id="test-group")

    @consumer.handler(KafkaTopics.MESSAGES_INBOUND)
    async def handle_a(_event, _key):
        return None

    @consumer.handler(KafkaTopics.MESSAGES_INBOUND)
    async def handle_b(_event, _key):
        return None

    assert await consumer.get_handlers() == {
        KafkaTopics.MESSAGES_INBOUND.name: ["handle_a", "handle_b"]
    }
    for method in ("subscribe", "consume"):
        try:
            await getattr(consumer, method)()
            raise AssertionError(f"Expected RuntimeError from {method} before start")
        except RuntimeError:
            pass
