"""
AI Agent Worker

Kafka consumer worker that processes inbound messages using the AI agent.
Runs as a separate service/process.
"""

from __future__ import annotations

import asyncio
from typing import Any, Dict, Optional
from uuid import UUID

from app.agent.agent import agent as ai_agent
from app.core.config import settings
from app.core.database import session_scope
from app.core.logging_config import get_logger, setup_logging
from app.crud import conversation as conversation_crud
from app.crud import message as message_crud
from app.events import EventTypes, KafkaTopics, kafka_producer
from app.events.kafka_consumer import KafkaConsumer
from app.models import Message

logger = get_logger(__name__)


class AgentWorker:
    """
    Worker that consumes messages.inbound events and processes them with the
    AI agent. Uses its own Kafka consumer group so it never steals events from
    the outbound dispatcher.
    """

    def __init__(
        self,
        consumer: Optional[Any] = None,
        producer: Optional[Any] = None,
        agent: Optional[Any] = None,
    ) -> None:
        self.consumer = consumer or KafkaConsumer(
            group_id=f"{settings.KAFKA_GROUP_ID}-worker"
        )
        self.producer = producer or kafka_producer
        self.agent = agent or ai_agent
        self.running = False

    async def start(self) -> None:
        """Initialize the worker."""
        setup_logging()
        logger.info("Starting AI Agent Worker")
        await self.producer.start()
        await self.consumer.start()
        self._register_handlers()

    async def stop(self) -> None:
        """Stop the worker."""
        logger.info("Stopping AI Agent Worker")
        await self.consumer.stop()
        await self.producer.stop()
        logger.info("Worker stopped")

    def _register_handlers(self) -> None:
        """Register Kafka event handlers."""

        @self.consumer.handler(KafkaTopics.MESSAGES_INBOUND)
        async def handle_inbound_message(event: Dict[str, Any], key: UUID) -> None:
            """Process one message.received event."""
            try:
                event_type = event.get("event_type")
                payload = event.get("payload", {})

                if event_type != EventTypes.MESSAGE_RECEIVED:
                    logger.warning("Unexpected event type", event_type=event_type)
                    return

                conversation_id = UUID(payload["conversation_id"])
                customer_id = UUID(payload["customer_id"])
                message_id = UUID(payload["message_id"])
                content = payload["content"]
                channel = payload["channel"]

                logger.info(
                    "Processing inbound message",
                    conversation_id=str(conversation_id),
                    customer_id=str(customer_id),
                    message_id=str(message_id),
                    channel=channel,
                    content_length=len(content),
                )

                result = await self.agent.process_message(
                    conversation_id=conversation_id,
                    customer_id=customer_id,
                    message_content=content,
                    message_id=message_id,
                )

                if not result["success"]:
                    logger.error(
                        "Agent failed to process message",
                        conversation_id=str(conversation_id),
                        error=result.get("error"),
                    )
                    response_text = result.get(
                        "response",
                        "I'm sorry, I encountered an error. Please try again.",
                    )
                else:
                    response_text = result["response"]
                    logger.info(
                        "Agent response generated",
                        conversation_id=str(conversation_id),
                        response_length=len(response_text),
                        latency_ms=result["latency_ms"],
                        tool_calls=result["tool_calls"],
                    )

                # 1. Save agent response as message
                await self._save_agent_response(
                    conversation_id=conversation_id,
                    content=response_text,
                    agent_type="openai",
                )

                # 2. Publish outbound message event
                await self.producer.publish(
                    topic=KafkaTopics.MESSAGES_OUTBOUND,
                    event_type=EventTypes.MESSAGE_SENT,
                    key=conversation_id,
                    payload={
                        "conversation_id": str(conversation_id),
                        "customer_id": str(customer_id),
                        "channel": channel,
                        "content": response_text,
                        "message_type": "text",
                        "sender_type": "agent",
                        "original_message_id": str(message_id),
                    },
                )

                # 3. Mark conversation as pending (waiting for customer response)
                await self._mark_conversation_pending(conversation_id)

                logger.info(
                    "Inbound message processed successfully",
                    conversation_id=str(conversation_id),
                )

            except Exception as e:
                logger.error(
                    "Failed to handle inbound message",
                    error=str(e),
                    exc_info=True,
                )

    async def _save_agent_response(
        self,
        conversation_id: UUID,
        content: str,
        agent_type: str = "openai",
    ) -> Message:
        """Persist the agent response as a Message record."""
        async with session_scope() as db:
            return await message_crud.create_in_conversation(
                db,
                conversation_id=conversation_id,
                sender_type="agent",
                sender_id=None,
                content=content,
                message_type="text",
                metadata={"agent_type": agent_type},
            )

    async def _mark_conversation_pending(self, conversation_id: UUID) -> None:
        """
        Move an active conversation to 'pending'.

        Conversations already escalated by agent tools are left untouched so an
        escalation is never overwritten after a reply is generated.
        """
        async with session_scope() as db:
            conv = await conversation_crud.get(db, conversation_id)
            if not conv:
                logger.warning(
                    "Conversation not found while updating status",
                    conversation_id=str(conversation_id),
                )
                return
            if conv.status != "active":
                logger.debug(
                    "Skipping pending transition",
                    conversation_id=str(conversation_id),
                    status=conv.status,
                )
                return
            await conversation_crud.update_status(db, conversation_id, status="pending")

    async def run(self) -> None:
        """Start the worker and consume messages until interrupted."""
        await self.start()
        try:
            logger.info("Subscribing to Kafka topics")
            await self.consumer.subscribe()
            logger.info("Starting message consumption")
            self.running = True
            await self.consumer.consume()
        except KeyboardInterrupt:
            logger.info("Received shutdown signal")
        except Exception as e:
            logger.error("Worker crashed", error=str(e), exc_info=True)
            raise
        finally:
            self.running = False
            await self.stop()


async def main() -> None:
    """Entrypoint for running worker as standalone process."""
    worker = AgentWorker()
    await worker.run()


if __name__ == "__main__":
    asyncio.run(main())
