"""
AI Agent Worker

Kafka consumer worker that processes inbound messages using the AI agent.
Runs as a separate service/process.
"""

import asyncio
import logging
from typing import Dict, Any
from uuid import UUID
import json

from app.core.config import settings
from app.core.logging_config import setup_logging
from app.core.database import get_db
from app.events import kafka_consumer, kafka_producer, KafkaTopics, EventTypes
from app.agent.agent import agent as ai_agent
from app.crud import message as message_crud, conversation as conversation_crud
from app.models import Message

logger = logging.getLogger(__name__)


class AgentWorker:
    """
    Worker that consumes inbound messages and processes them with AI agent.

    Usage:
        worker = AgentWorker()
        await worker.run()
    """

    def __init__(self):
        self.consumer = kafka_consumer
        self.producer = kafka_producer
        self.running = False

    async def start(self) -> None:
        """Initialize the worker."""
        setup_logging()
        logger.info("Starting AI Agent Worker")

        # Start producer and consumer
        await self.producer.start()
        await self.consumer.start()

        # Register event handlers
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
        async def handle_inbound_message(event: Dict[str, Any], key: UUID):
            """
            Handle inbound message from any channel.

            Event structure from kafka_producer.publish_message_received:
            {
                "event_id": uuid,
                "event_type": "message.received",
                "timestamp": iso8601,
                "payload": {
                    "message_id": uuid,
                    "conversation_id": uuid,
                    "customer_id": uuid,
                    "channel": "web|gmail|whatsapp",
                    "content": "message text",
                    "message_type": "text|image|file|...",
                    "sender_type": "customer",
                    "channel_message_id": "optional original id"
                }
            }
            """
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
                    conversation_id=conversation_id,
                    customer_id=customer_id,
                    message_id=message_id,
                    channel=channel,
                    content_length=len(content)
                )

                # Process with AI agent
                result = await ai_agent.process_message(
                    conversation_id=conversation_id,
                    customer_id=customer_id,
                    message_content=content,
                    message_id=message_id
                )

                if not result["success"]:
                    logger.error(
                        "Agent failed to process message",
                        conversation_id=conversation_id,
                        error=result.get("error")
                    )
                    # Still try to send a fallback response
                    response_text = result.get("response", "I'm sorry, I encountered an error. Please try again.")
                else:
                    response_text = result["response"]
                    logger.info(
                        "Agent response generated",
                        conversation_id=conversation_id,
                        response_length=len(response_text),
                        latency_ms=result["latency_ms"],
                        tool_calls=result["tool_calls"]
                    )

                # 1. Save agent response as message
                await self._save_agent_response(
                    conversation_id=conversation_id,
                    content=response_text,
                    agent_type="openai"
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
                        "original_message_id": str(message_id)
                    }
                )

                # 3. Mark conversation as pending (waiting for customer response)
                await conversation_crud.update_status(
                    conversation_crud._session(),
                    conversation_id,
                    status="pending"
                )

                logger.info(
                    "Inbound message processed successfully",
                    conversation_id=conversation_id
                )

            except Exception as e:
                logger.error(
                    "Failed to handle inbound message",
                    error=str(e),
                    exc_info=True
                )

    async def _save_agent_response(
        self,
        conversation_id: UUID,
        content: str,
        agent_type: str = "openai"
    ) -> Message:
        """
        Save agent's response as a Message record.

        Args:
            conversation_id: Conversation UUID
            content: Response text
            agent_type: Type of agent that generated response

        Returns:
            Created Message
        """
        # Get a new DB session
        # Note: In production, we'd inject session for better transaction management
        async for db in get_db():
            try:
                msg = await message_crud.create_in_conversation(
                    db,
                    conversation_id=conversation_id,
                    sender_type="agent",
                    sender_id=None,  # System agent, no specific agent ID yet
                    content=content,
                    message_type="text",
                    extra_data={"agent_type": agent_type}
                )
                await db.commit()
                return msg
            except Exception as e:
                await db.rollback()
                logger.error("Failed to save agent response", error=str(e))
                raise

    async def run(self) -> None:
        """
        Main worker loop.

        Starts consumer and begins processing messages.
        This is a blocking call.
        """
        await self.start()

        try:
            logger.info("Subscribing to Kafka topics")
            await self.consumer.subscribe()

            logger.info("Starting message consumption")
            await self.consumer.consume()
        except KeyboardInterrupt:
            logger.info("Received shutdown signal")
        except Exception as e:
            logger.error("Worker crashed", error=str(e), exc_info=True)
            raise
        finally:
            await self.stop()


# Standalone worker entrypoint
async def main():
    """Entrypoint for running worker as standalone process."""
    worker = AgentWorker()
    await worker.run()


if __name__ == "__main__":
    asyncio.run(main())
