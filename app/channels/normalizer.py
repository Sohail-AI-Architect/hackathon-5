"""
Channel Normalizer

Converts channel-specific payloads into canonical InboundMessage format.
Handles customer identification and conversation lookups.
"""

from typing import Optional, Tuple
import uuid
from uuid import UUID
from app.channels.models import (
    InboundMessage,
    WhatsAppWebhookPayload,
    GmailWebhookPayload,
    WebFormPayload
)
from app.crud import customer as customer_crud, conversation as conversation_crud
from app.core.database import get_db
from app.events import kafka_producer
import logging

logger = logging.getLogger(__name__)


class ChannelNormalizer:
    """
    Normalizes inbound messages from various channels into a common format.

    Responsibilities:
    1. Parse channel-specific payload
    2. Extract customer identifier
    3. Look up or create customer
    4. Find or create conversation
    5. Build InboundMessage
    6. Publish to Kafka
    """

    async def normalize_and_publish(
        self,
        channel: str,
        raw_payload: dict,
        content: str,
        sender_info: dict,
        message_id: Optional[str] = None,
        message_type: str = "text"
    ) -> Tuple[InboundMessage, bool]:
        """
        Main entry point: normalize payload and publish to Kafka.

        Args:
            channel: Source channel (web, gmail, whatsapp)
            raw_payload: Full channel payload dict
            content: Extracted message text
            sender_info: Dict with identifier_type, identifier_value, customer_name?
            message_id: Optional channel message ID
            message_type: Message type (text, image, etc.)

        Returns:
            (InboundMessage, created_new_customer)
        """
        async for db in get_db():
            try:
                # 1. Get or create customer
                customer, created = await self._get_or_create_customer(
                    db,
                    channel=channel,
                    identifier_type=sender_info["identifier_type"],
                    identifier_value=sender_info["identifier_value"],
                    metadata={"name": sender_info.get("name")}
                )

                # 2. Get or create channel config
                from app.models import ChannelConfig
                result = await db.execute(
                    ChannelConfig.__table__.select().where(
                        ChannelConfig.channel_name == channel,
                        ChannelConfig.is_active == True
                    )
                )
                channel_config = result.fetchone()
                if not channel_config:
                    raise ValueError(f"Active channel config not found for {channel}")

                channel_id = channel_config.id

                # 3. Find or create conversation
                conv = await self._find_or_create_conversation(
                    db,
                    customer_id=customer.id,
                    channel_id=channel_id,
                    subject=sender_info.get("subject", "New Conversation")
                )

                # 4. Build InboundMessage
                inbound = InboundMessage(
                    message_id=uuid.uuid4(),
                    conversation_id=conv.id,
                    customer_id=customer.id,
                    channel=channel,
                    content=content,
                    message_type=message_type,
                    sender_type="customer",
                    channel_message_id=message_id,
                    raw_payload=raw_payload,
                    metadata={
                        "sender_name": sender_info.get("name"),
                        "created_via": channel
                    }
                )

                # 5. Publish to Kafka
                await kafka_producer.publish_message_received(
                    message_id=inbound.message_id,
                    conversation_id=inbound.conversation_id,
                    customer_id=inbound.customer_id,
                    channel=inbound.channel,
                    content=inbound.content,
                    message_type=inbound.message_type,
                    sender_type=inbound.sender_type,
                    channel_message_id=inbound.channel_message_id,
                    raw_payload=inbound.raw_payload
                )

                await db.commit()
                logger.info(
                    "Message normalized and published",
                    channel=channel,
                    conversation_id=conv.id,
                    customer_id=customer.id,
                    created_new_customer=created
                )

                return inbound, created

            except Exception as e:
                await db.rollback()
                logger.error(
                    "Failed to normalize and publish",
                    channel=channel,
                    error=str(e),
                    exc_info=True
                )
                raise

    async def _get_or_create_customer(
        self,
        db,
        *,
        channel: str,
        identifier_type: str,
        identifier_value: str,
        metadata: Optional[dict] = None
    ) -> Tuple[bool, "Customer"]:
        """
        Get existing customer by identifier or create new one.

        Returns:
            (created, customer)
        """
        # Try to find existing customer
        existing = await customer_crud.get_by_identifier(
            db,
            identifier_type=identifier_type,
            identifier_value=identifier_value,
            channel=channel
        )

        if existing:
            logger.debug("Found existing customer", customer_id=existing.id)
            return existing, False

        # Create new customer with identifier
        new_customer = await customer_crud.create_with_identifier(
            db,
            obj_in={"extra_data": metadata or {}},
            identifier_type=identifier_type,
            identifier_value=identifier_value,
            channel=channel,
            is_primary=True
        )

        logger.info("Created new customer", customer_id=new_customer.id, channel=channel)
        return new_customer, True

    async def _find_or_create_conversation(
        self,
        db,
        *,
        customer_id: UUID,
        channel_id: UUID,
        subject: str
    ) -> "Conversation":
        """
        Find active conversation for customer+channel or create new one.

        Uses conversation status to group messages into threads.
        """
        # Check for active conversation
        active_convs = await conversation_crud.get_active_by_customer(
            db,
            customer_id=customer_id
        )

        # Look for conversation with matching channel
        for conv in active_convs:
            if conv.channel_id == channel_id:
                logger.debug(
                    "Found active conversation",
                    conversation_id=conv.id,
                    customer_id=customer_id
                )
                return conv

        # Create new conversation
        new_conv = await conversation_crud.create_with_customer(
            db,
            customer_id=customer_id,
            channel_id=channel_id,
            subject=subject,
            metadata={"source": "inbound"}
        )

        logger.info(
            "Created new conversation",
            conversation_id=new_conv.id,
            customer_id=customer_id,
            channel_id=channel_id
        )
        return new_conv


# Singleton instance
normalizer = ChannelNormalizer()
