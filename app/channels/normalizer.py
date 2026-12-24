"""
Channel Normalizer

Converts channel-specific payloads into canonical InboundMessage format.
Persists the customer, conversation, and inbound message, then publishes the
message event to Kafka so the agent worker can process it.
"""

from __future__ import annotations

import uuid
from typing import Any, Optional, Tuple
from uuid import UUID

from sqlalchemy import select

from app.channels.models import InboundMessage
from app.core.database import session_scope
from app.core.logging_config import get_logger
from app.crud import conversation as conversation_crud
from app.crud import customer as customer_crud
from app.crud import customer_identifier as customer_identifier_crud
from app.crud import message as message_crud
from app.events import kafka_producer
from app.models import ChannelConfig

logger = get_logger(__name__)


class ChannelNormalizer:
    """Normalize inbound channel messages, persist them, and publish to Kafka."""

    async def normalize_and_publish(
        self,
        channel: str,
        raw_payload: dict,
        content: str,
        sender_info: dict,
        message_id: Optional[str] = None,
        message_type: str = "text",
    ) -> Tuple[InboundMessage, bool]:
        """Persist customer/conversation/message and publish to messages.inbound."""
        async with session_scope() as db:
            try:
                # 1. Get or create customer
                customer, created = await self._get_or_create_customer(
                    db,
                    channel=channel,
                    identifier_type=sender_info["identifier_type"],
                    identifier_value=sender_info["identifier_value"],
                    metadata={"name": sender_info.get("name")},
                )

                # 2. Load active channel config (seeded by schema.sql)
                result = await db.execute(
                    select(ChannelConfig).where(
                        ChannelConfig.channel_name == channel,
                        ChannelConfig.is_active == True,  # noqa: E712
                    )
                )
                channel_config = result.scalar_one_or_none()
                if not channel_config:
                    raise ValueError(f"Active channel config not found for {channel}")

                # 3. Find or create active conversation for this customer+channel
                conv = await self._find_or_create_conversation(
                    db,
                    customer_id=customer.id,
                    channel_id=channel_config.id,
                    subject=sender_info.get("subject") or "New Conversation",
                )

                # 4. Persist inbound message (source of truth for transcripts and
                #    for agent_metrics.message_id foreign key integrity)
                message_uuid = uuid.uuid4()
                message_metadata = {
                    "sender_name": sender_info.get("name"),
                    "created_via": channel,
                }
                saved_message = await message_crud.create_in_conversation(
                    db,
                    message_id=message_uuid,
                    conversation_id=conv.id,
                    sender_type="customer",
                    sender_id=customer.id,
                    content=content,
                    message_type=message_type,
                    channel_message_id=message_id,
                    raw_payload=raw_payload,
                    metadata=message_metadata,
                )

                inbound = InboundMessage(
                    message_id=saved_message.id,
                    conversation_id=conv.id,
                    customer_id=customer.id,
                    channel=channel,
                    content=content,
                    message_type=message_type,
                    sender_type="customer",
                    channel_message_id=message_id,
                    raw_payload=raw_payload,
                    metadata=message_metadata,
                )

                # 5. Commit before publishing so consumers can always resolve
                #    the referenced conversation/message rows.
                await db.commit()

                # 6. Publish to Kafka
                await kafka_producer.publish_message_received(
                    message_id=inbound.message_id,
                    conversation_id=inbound.conversation_id,
                    customer_id=inbound.customer_id,
                    channel=inbound.channel,
                    content=inbound.content,
                    message_type=inbound.message_type,
                    sender_type=inbound.sender_type,
                    channel_message_id=inbound.channel_message_id,
                    raw_payload=inbound.raw_payload,
                )

                logger.info(
                    "Message normalized and published",
                    channel=channel,
                    conversation_id=str(conv.id),
                    customer_id=str(customer.id),
                    message_id=str(saved_message.id),
                    created_new_customer=created,
                )
                return inbound, created

            except Exception as e:
                await db.rollback()
                logger.error(
                    "Failed to normalize and publish",
                    channel=channel,
                    error=str(e),
                    exc_info=True,
                )
                raise

    async def _get_or_create_customer(
        self,
        db: Any,
        *,
        channel: str,
        identifier_type: str,
        identifier_value: str,
        metadata: Optional[dict] = None,
    ) -> Tuple[Any, bool]:
        """Get an existing customer by identifier or create a new customer."""
        existing = await customer_crud.get_by_identifier(
            db,
            identifier_type=identifier_type,
            identifier_value=identifier_value,
            channel=channel,
        )
        if existing:
            logger.debug("Found existing customer", customer_id=str(existing.id))
            return existing, False

        # Cross-channel identity: if the same email/phone is already known on
        # another channel, attach a new primary identifier to that customer
        # instead of creating a duplicate profile.
        linked = await customer_identifier_crud.find_by_type_value(
            db,
            identifier_type=identifier_type,
            identifier_value=identifier_value,
        )
        if linked:
            await customer_crud.add_identifier(
                db,
                customer_id=linked.customer_id,
                identifier_type=identifier_type,
                identifier_value=identifier_value,
                channel=channel,
                is_primary=True,
            )
            logger.info(
                "Linked existing customer to new channel",
                customer_id=str(linked.customer_id),
                channel=channel,
            )
            linked_customer = await customer_crud.get(db, linked.customer_id)
            if linked_customer is not None:
                return linked_customer, False

        new_customer = await customer_crud.create_with_identifier(
            db,
            obj_in={"extra_data": metadata or {}},
            identifier_type=identifier_type,
            identifier_value=identifier_value,
            channel=channel,
            is_primary=True,
        )
        logger.info("Created new customer", customer_id=str(new_customer.id), channel=channel)
        return new_customer, True

    async def _find_or_create_conversation(
        self,
        db: Any,
        *,
        customer_id: UUID,
        channel_id: UUID,
        subject: str,
    ) -> Any:
        """Find an active conversation for customer+channel or create one."""
        active_convs = await conversation_crud.get_open_by_customer(db, customer_id=customer_id)
        for conv in active_convs:
            if conv.channel_id == channel_id:
                logger.debug(
                    "Found active conversation",
                    conversation_id=str(conv.id),
                    customer_id=str(customer_id),
                )
                return conv

        new_conv = await conversation_crud.create_with_customer(
            db,
            customer_id=customer_id,
            channel_id=channel_id,
            subject=subject,
            metadata={"source": "inbound"},
        )
        logger.info(
            "Created new conversation",
            conversation_id=str(new_conv.id),
            customer_id=str(customer_id),
            channel_id=str(channel_id),
        )
        return new_conv


# Singleton instance
normalizer = ChannelNormalizer()
