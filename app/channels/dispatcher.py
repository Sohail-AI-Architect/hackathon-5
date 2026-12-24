"""
Outbound Message Dispatcher

Consumes messages.outbound events and sends them through the appropriate
channel sender (WhatsApp, Gmail, Web). Uses its own Kafka consumer group.
"""

from __future__ import annotations

import asyncio
from typing import Any, Dict, Optional
from uuid import UUID

from app.channels.gmail_sender import GmailSender
from app.channels.models import OutboundMessage
from app.channels.web_sender import WebSender
from app.channels.whatsapp_sender import WhatsAppSender
from app.core.config import settings
from app.core.logging_config import get_logger, setup_logging
from app.events import EventTypes, KafkaTopics
from app.events.kafka_consumer import KafkaConsumer

logger = get_logger(__name__)


class MessageDispatcher:
    """Dispatches outbound messages to their respective channels."""

    def __init__(
        self,
        consumer: Optional[Any] = None,
        senders: Optional[Dict[str, Any]] = None,
    ) -> None:
        self.consumer = consumer or KafkaConsumer(
            group_id=f"{settings.KAFKA_GROUP_ID}-dispatcher"
        )
        self.senders = senders or {
            "whatsapp": WhatsAppSender(),
            "gmail": GmailSender(),
            "web": WebSender(),
        }
        self.running = False

    async def start(self) -> None:
        """Initialize the dispatcher."""
        setup_logging()
        logger.info("Starting Message Dispatcher")
        await self.consumer.start()
        self._register_handler()

    async def stop(self) -> None:
        """Stop the dispatcher."""
        logger.info("Stopping Message Dispatcher")
        await self.consumer.stop()
        logger.info("Dispatcher stopped")

    def _register_handler(self) -> None:
        """Register the outbound message handler."""

        @self.consumer.handler(KafkaTopics.MESSAGES_OUTBOUND)
        async def handle_outbound_message(event: Dict[str, Any], key: UUID) -> None:
            """Send one outbound message event through the channel sender."""
            try:
                event_type = event.get("event_type")
                payload = event.get("payload", {})

                if event_type != EventTypes.MESSAGE_SENT:
                    logger.warning("Unexpected event type", event_type=event_type)
                    return

                outbound_msg = OutboundMessage(**payload)
                logger.info(
                    "Dispatching outbound message",
                    channel=outbound_msg.channel,
                    conversation_id=str(outbound_msg.conversation_id),
                    content_length=len(outbound_msg.content),
                )

                sender = self.senders.get(outbound_msg.channel)
                if not sender:
                    logger.error("Unknown channel", channel=outbound_msg.channel)
                    return

                success = await sender.send(outbound_msg)
                if success:
                    logger.info(
                        "Message sent successfully",
                        channel=outbound_msg.channel,
                        conversation_id=str(outbound_msg.conversation_id),
                    )
                else:
                    logger.error(
                        "Failed to send message",
                        channel=outbound_msg.channel,
                        conversation_id=str(outbound_msg.conversation_id),
                    )
            except Exception as e:
                logger.error(
                    "Failed to handle outbound message",
                    error=str(e),
                    exc_info=True,
                )

    async def run(self) -> None:
        """Start the dispatcher and consume outbound events until interrupted."""
        await self.start()
        try:
            logger.info("Subscribing to outbound messages")
            await self.consumer.subscribe()
            logger.info("Starting dispatch loop")
            self.running = True
            await self.consumer.consume()
        except KeyboardInterrupt:
            logger.info("Received shutdown signal")
        except Exception as e:
            logger.error("Dispatcher crashed", error=str(e), exc_info=True)
            raise
        finally:
            self.running = False
            await self.stop()


async def main() -> None:
    """Entrypoint for running dispatcher as standalone process."""
    dispatcher = MessageDispatcher()
    await dispatcher.run()


if __name__ == "__main__":
    asyncio.run(main())
