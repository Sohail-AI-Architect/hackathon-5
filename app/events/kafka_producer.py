"""
Kafka Producer

Async Kafka producer using aiokafka.
Provides high-level methods for publishing domain events.
"""

import json
import uuid
from datetime import datetime, timezone
from typing import Any, Dict, Optional

from aiokafka import AIOKafkaProducer
from aiokafka.errors import KafkaError

from app.core.config import settings
from app.core.logging_config import get_logger
from app.events.topics import EventTypes, KafkaTopics

logger = get_logger(__name__)


class KafkaProducer:
    """
    Async Kafka producer wrapper with domain-specific publish methods.

    Usage:
        producer = KafkaProducer()
        await producer.start()
        await producer.publish_message_received(message_data)
        await producer.flush()
        await producer.stop()
    """

    def __init__(self):
        self._producer: Optional[AIOKafkaProducer] = None
        self._bootstrap_servers = settings.KAFKA_BOOTSTRAP_SERVERS

    async def start(self) -> None:
        """Start the Kafka producer."""
        if self._producer is not None:
            logger.warning("Producer already started")
            return

        self._producer = AIOKafkaProducer(
            bootstrap_servers=self._bootstrap_servers,
            value_serializer=lambda v: json.dumps(v, default=str).encode('utf-8'),
            key_serializer=lambda k: str(k).encode('utf-8') if k else None,
            acks='all',  # Wait for all replicas to acknowledge
            enable_idempotence=True,  # Exactly-once producer semantics
        )

        try:
            await self._producer.start()
            logger.info("Kafka producer started", bootstrap_servers=self._bootstrap_servers)
        except KafkaError as e:
            logger.error("Failed to start Kafka producer", error=str(e))
            await self._safe_stop()
            raise

    async def _safe_stop(self) -> None:
        """Best-effort cleanup after a failed start."""
        if self._producer is not None:
            try:
                await self._producer.stop()
            except Exception:  # pragma: no cover - defensive cleanup
                logger.warning("Failed to stop Kafka producer during cleanup")
            finally:
                self._producer = None

    async def stop(self) -> None:
        """Stop the Kafka producer."""
        await self._safe_stop()
        logger.info("Kafka producer stopped")

    async def flush(self, timeout_ms: int = 10000) -> None:
        """Flush any buffered messages."""
        if self._producer is not None:
            await self._producer.flush(timeout_ms=timeout_ms)

    async def publish(
        self,
        topic: KafkaTopics,
        event_type: str,
        payload: Dict[str, Any],
        key: Optional[uuid.UUID] = None
    ) -> None:
        """
        Publish a generic event to a Kafka topic.

        Args:
            topic: Kafka topic
            event_type: Type of event (from EventTypes)
            payload: Event payload dictionary
            key: Optional message key (for partitioning)
        """
        if self._producer is None:
            raise RuntimeError("Producer not started. Call await producer.start() first.")

        message = {
            "event_id": str(uuid.uuid4()),
            "event_type": event_type,
            "timestamp": datetime.now(timezone.utc).isoformat(),
            "payload": payload
        }

        try:
            await self._producer.send_and_wait(
                topic.name,
                key=key,
                value=message
            )
            logger.debug(
                "Event published",
                topic=topic.name,
                event_type=event_type,
                key=key
            )
        except KafkaError as e:
            logger.error(
                "Failed to publish event",
                topic=topic.name,
                event_type=event_type,
                key=key,
                error=str(e)
            )
            raise

    # Domain-specific publish methods

    async def publish_message_received(
        self,
        *,
        message_id: uuid.UUID,
        conversation_id: uuid.UUID,
        customer_id: uuid.UUID,
        channel: str,
        content: str,
        message_type: str = "text",
        sender_type: str = "customer",
        channel_message_id: Optional[str] = None,
        raw_payload: Optional[Dict] = None
    ) -> None:
        """
        Publish inbound message event.

        Triggered when a new message arrives from any channel.
        """
        await self.publish(
            topic=KafkaTopics.MESSAGES_INBOUND,
            event_type=EventTypes.MESSAGE_RECEIVED,
            key=conversation_id,
            payload={
                "message_id": str(message_id),
                "conversation_id": str(conversation_id),
                "customer_id": str(customer_id),
                "channel": channel,
                "content": content,
                "message_type": message_type,
                "sender_type": sender_type,
                "channel_message_id": channel_message_id,
                "raw_payload": raw_payload or {}
            }
        )

    async def publish_ticket_created(
        self,
        *,
        ticket_id: uuid.UUID,
        conversation_id: uuid.UUID,
        customer_id: uuid.UUID,
        priority: str,
        sla_deadline: datetime
    ) -> None:
        """
        Publish ticket created event.

        Triggered when AI agent creates a new ticket.
        """
        await self.publish(
            topic=KafkaTopics.TICKETS_EVENTS,
            event_type=EventTypes.TICKET_CREATED,
            key=ticket_id,
            payload={
                "ticket_id": str(ticket_id),
                "conversation_id": str(conversation_id),
                "customer_id": str(customer_id),
                "priority": priority,
                "sla_deadline": sla_deadline.isoformat(),
                "created_at": datetime.now(timezone.utc).isoformat()
            }
        )

    async def publish_ticket_updated(
        self,
        *,
        ticket_id: uuid.UUID,
        status: str,
        assigned_agent_id: Optional[uuid.UUID] = None,
        escalation_reason: Optional[str] = None
    ) -> None:
        """
        Publish ticket updated event.

        Triggered when ticket status changes or assignment occurs.
        """
        await self.publish(
            topic=KafkaTopics.TICKETS_EVENTS,
            event_type=EventTypes.TICKET_UPDATED,
            key=ticket_id,
            payload={
                "ticket_id": str(ticket_id),
                "status": status,
                "assigned_agent_id": str(assigned_agent_id) if assigned_agent_id else None,
                "escalation_reason": escalation_reason,
                "updated_at": datetime.now(timezone.utc).isoformat()
            }
        )

    async def publish_ticket_resolved(
        self,
        *,
        ticket_id: uuid.UUID,
        resolution_notes: Optional[str] = None
    ) -> None:
        """
        Publish ticket resolved event.

        Triggered when ticket is marked as resolved.
        """
        await self.publish(
            topic=KafkaTopics.TICKETS_EVENTS,
            event_type=EventTypes.TICKET_RESOLVED,
            key=ticket_id,
            payload={
                "ticket_id": str(ticket_id),
                "resolution_notes": resolution_notes,
                "resolved_at": datetime.now(timezone.utc).isoformat()
            }
        )

    async def publish_agent_metric(
        self,
        *,
        agent_type: str,
        conversation_id: uuid.UUID,
        message_id: Optional[uuid.UUID],
        tokens_used: int,
        latency_ms: int,
        prompt_tokens: Optional[int] = None,
        completion_tokens: Optional[int] = None,
        confidence_score: Optional[float] = None,
        model_used: Optional[str] = None,
        tool_calls: int = 0,
        tool_response_time_ms: Optional[int] = None,
        error_count: int = 0
    ) -> None:
        """
        Publish agent performance metric.

        Triggered after AI agent processes a message.
        """
        await self.publish(
            topic=KafkaTopics.AGENT_METRICS,
            event_type=EventTypes.AGENT_METRIC_COLLECTED,
            key=conversation_id,
            payload={
                "agent_type": agent_type,
                "conversation_id": str(conversation_id),
                "message_id": str(message_id) if message_id else None,
                "tokens_used": tokens_used,
                "prompt_tokens": prompt_tokens,
                "completion_tokens": completion_tokens,
                "latency_ms": latency_ms,
                "confidence_score": confidence_score,
                "model_used": model_used,
                "tool_calls": tool_calls,
                "tool_response_time_ms": tool_response_time_ms,
                "error_count": error_count,
                "recorded_at": datetime.now(timezone.utc).isoformat()
            }
        )


# Singleton instance
kafka_producer = KafkaProducer()
