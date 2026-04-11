"""
Outbound Message Dispatcher

Consumes messages from messages.outbound Kafka topic and sends them
via the appropriate channel (WhatsApp, Gmail, Web).

Each channel has its own sender implementation.
"""

import asyncio
import logging
from typing import Dict, Any
from uuid import UUID

from app.core.config import settings
from app.core.logging_config import setup_logging
from app.events import kafka_consumer, kafka_producer, KafkaTopics
from app.channels.models import OutboundMessage
from app.channels.whatsapp_sender import WhatsAppSender
from app.channels.gmail_sender import GmailSender
from app.channels.web_sender import WebSender

logger = logging.getLogger(__name__)


class MessageDispatcher:
    """
    Dispatches outbound messages to their respective channels.

    Consumes from messages.outbound topic and routes to channel-specific senders.
    """

    def __init__(self):
        self.consumer = kafka_consumer
        self.senders = {
            "whatsapp": WhatsAppSender(),
            "gmail": GmailSender(),
            "web": WebSender()
        }
        self.running = False

    async def start(self) -> None:
        """Initialize the dispatcher."""
        setup_logging()
        logger.info("Starting Message Dispatcher")

        # Start consumer
        await self.consumer.start()

        # Register handler
        self._register_handler()

    async def stop(self) -> None:
        """Stop the dispatcher."""
        logger.info("Stopping Message Dispatcher")
        await self.consumer.stop()
        logger.info("Dispatcher stopped")

    def _register_handler(self) -> None:
        """Register outbound message handler."""

        @self.consumer.handler(KafkaTopics.MESSAGES_OUTBOUND)
        async def handle_outbound_message(event: Dict[str, Any], key: UUID):
            """
            Process outbound message from Kafka.

            Event structure:
            {
                "event_id": uuid,
                "event_type": "message.sent",
                "timestamp": iso8601,
                "payload": {
                    "conversation_id": uuid,
                    "customer_id": uuid,
                    "channel": "web|gmail|whatsapp",
                    "content": "Response text",
                    "message_type": "text",
                    "sender_type": "agent",
                    "original_message_id": uuid?
                }
            }
            """
            try:
                event_type = event.get("event_type")
                payload = event.get("payload", {})

                if event_type != "message.sent":
                    logger.warning("Unexpected event type", event_type=event_type)
                    return

                # Parse outbound message
                outbound_msg = OutboundMessage(**payload)

                logger.info(
                    "Dispatching outbound message",
                    channel=outbound_msg.channel,
                    conversation_id=outbound_msg.conversation_id,
                    content_length=len(outbound_msg.content)
                )

                # Get sender for channel
                sender = self.senders.get(outbound_msg.channel)
                if not sender:
                    logger.error("Unknown channel", channel=outbound_msg.channel)
                    return

                # Send message via channel
                success = await sender.send(outbound_msg)

                if success:
                    logger.info(
                        "Message sent successfully",
                        channel=outbound_msg.channel,
                        conversation_id=outbound_msg.conversation_id
                    )
                else:
                    logger.error(
                        "Failed to send message",
                        channel=outbound_msg.channel,
                        conversation_id=outbound_msg.conversation_id
                    )
                    # Could implement retry logic or dead letter queue

            except Exception as e:
                logger.error(
                    "Failed to handle outbound message",
                    error=str(e),
                    exc_info=True
                )

    async def run(self) -> None:
        """
        Main dispatcher loop (blocking).
        """
        await self.start()

        try:
            logger.info("Subscribing to outbound messages")
            await self.consumer.subscribe()

            logger.info("Starting dispatch loop")
            await self.consumer.consume()
        except KeyboardInterrupt:
            logger.info("Received shutdown signal")
        except Exception as e:
            logger.error("Dispatcher crashed", error=str(e), exc_info=True)
            raise
        finally:
            await self.stop()


async def main():
    """Entrypoint for running dispatcher."""
    dispatcher = MessageDispatcher()
    await dispatcher.run()


if __name__ == "__main__":
    asyncio.run(main())
