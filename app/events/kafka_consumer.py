"""
Kafka Consumer

Async Kafka consumer using aiokafka for message processing.
Provides subscription to topics and message handling callbacks.
"""

import json
import uuid
from typing import Any, Callable, Dict, List, Optional

from aiokafka import AIOKafkaConsumer
from aiokafka.errors import KafkaError

from app.core.config import settings
from app.core.logging_config import get_logger
from app.events.topics import KafkaTopics

logger = get_logger(__name__)


class KafkaConsumer:
    """
    Async Kafka consumer wrapper with topic subscriptions.

    Usage:
        consumer = KafkaConsumer()
        await consumer.start()

        # Register handler for inbound messages
        @consumer.handler(KafkaTopics.MESSAGES_INBOUND)
        async def handle_message(event):
            event_type = event["event_type"]
            payload = event["payload"]
            # Process event...

        await consumer.subscribe()
        await consumer.consume()  # Blocking call
        await consumer.stop()
    """

    def __init__(self, group_id: Optional[str] = None):
        self._consumer: Optional[AIOKafkaConsumer] = None
        self._bootstrap_servers = settings.KAFKA_BOOTSTRAP_SERVERS
        self._group_id = group_id or settings.KAFKA_GROUP_ID
        self._handlers: Dict[str, List[Callable]] = {}
        self._running = False

    async def start(self) -> None:
        """Start the Kafka consumer."""
        if self._consumer is not None:
            logger.warning("Consumer already started")
            return

        # Topics are subscribed explicitly in subscribe() so consumers can be
        # shared by workers/dispatchers with different handler sets.
        topics = [topic.name for topic in KafkaTopics.get_all_topics()]
        logger.debug("Prepared topics for subscription", topics=topics)

        self._consumer = AIOKafkaConsumer(
            bootstrap_servers=self._bootstrap_servers,
            group_id=self._group_id,
            value_deserializer=lambda v: json.loads(v.decode('utf-8')),
            key_deserializer=lambda k: uuid.UUID(k.decode('utf-8')) if k else None,
            auto_offset_reset='earliest',  # Start from beginning if no offset
            enable_auto_commit=True,  # Auto-commit offsets
            auto_commit_interval_ms=5000,  # Commit every 5 seconds
            max_poll_interval_ms=300000,  # 5 minutes max between polls
            max_poll_records=10,  # Batch size
        )

        try:
            await self._consumer.start()
            logger.info(
                "Kafka consumer started",
                bootstrap_servers=self._bootstrap_servers,
                group_id=self._group_id,
                topics=topics
            )
        except KafkaError as e:
            logger.error("Failed to start Kafka consumer", error=str(e))
            await self._safe_stop()
            raise

    async def _safe_stop(self) -> None:
        """Best-effort cleanup after a failed start."""
        if self._consumer is not None:
            try:
                await self._consumer.stop()
            except Exception:  # pragma: no cover - defensive cleanup
                logger.warning("Failed to stop Kafka consumer during cleanup")
            finally:
                self._consumer = None
                self._running = False

    async def stop(self) -> None:
        """Stop the Kafka consumer."""
        await self._safe_stop()
        logger.info("Kafka consumer stopped")

    def handler(self, topic: KafkaTopics):
        """
        Decorator to register event handlers for a topic.

        Usage:
            @consumer.handler(KafkaTopics.MESSAGES_INBOUND)
            async def handle_message(event):
                # Process event
                pass
        """
        def decorator(func: Callable[[Dict[str, Any]], None]):
            if topic.name not in self._handlers:
                self._handlers[topic.name] = []
            self._handlers[topic.name].append(func)
            logger.debug("Registered handler", topic=topic.name, handler=func.__name__)
            return func
        return decorator

    async def subscribe(self) -> None:
        """
        Subscribe to all configured topics.
        (Called automatically on start, but can be called again if needed)
        """
        if self._consumer is None:
            raise RuntimeError("Consumer not started. Call await consumer.start() first.")

        topics = [topic.name for topic in KafkaTopics.get_all_topics()]
        self._consumer.subscribe(topics=topics)
        logger.info("Subscribed to topics", topics=topics)

    async def consume(self) -> None:
        """
        Start consuming messages (blocking call).

        This method runs indefinitely, calling registered handlers
        for each message received.
        """
        if self._consumer is None:
            raise RuntimeError("Consumer not started. Call await consumer.start() first.")

        self._running = True
        logger.info("Starting message consumption")

        try:
            async for message in self._consumer:
                topic = message.topic
                value = message.value
                key = message.key
                offset = message.offset
                partition = message.partition

                logger.debug(
                    "Received message",
                    topic=topic,
                    partition=partition,
                    offset=offset,
                    key=key
                )

                # Call all registered handlers for this topic
                if topic in self._handlers:
                    for handler in self._handlers[topic]:
                        try:
                            await handler(value, key)
                        except Exception as e:
                            logger.error(
                                "Handler failed",
                                topic=topic,
                                handler=handler.__name__,
                                error=str(e),
                                exc_info=True
                            )
                            # Continue processing other handlers
                else:
                    logger.debug("No handler registered", topic=topic)

        except KafkaError as e:
            logger.error("Kafka consumer error", error=str(e))
            raise
        except Exception as e:
            logger.error("Unexpected consumer error", error=str(e), exc_info=True)
            raise

    async def get_handlers(self) -> Dict[str, List[str]]:
        """Get list of registered handlers per topic (for debugging)."""
        return {
            topic: [h.__name__ for h in handlers]
            for topic, handlers in self._handlers.items()
        }


# Singleton instance (to be configured with specific group_id if needed)
kafka_consumer = KafkaConsumer()
