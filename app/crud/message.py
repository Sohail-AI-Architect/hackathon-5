"""
Message CRUD Operations

Database operations for Message model.
"""

from typing import Dict, List, Optional
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import Message

from .base import CRUDBase


class CRUDMessage(CRUDBase):
    """CRUD operations for Message model."""

    def __init__(self):
        super().__init__(Message)

    async def create_in_conversation(
        self,
        session: AsyncSession,
        *,
        conversation_id: UUID,
        sender_type: str,
        content: str,
        sender_id: Optional[UUID] = None,
        message_id: Optional[UUID] = None,
        message_type: str = "text",
        channel_message_id: Optional[str] = None,
        raw_payload: Optional[Dict] = None,
        metadata: Optional[Dict] = None
    ) -> Message:
        """
        Create a new message in a conversation.

        Args:
            session: Async database session
            conversation_id: UUID of the conversation
            sender_type: 'customer', 'agent', or 'system'
            content: Message content
            sender_id: UUID of sender (customer, agent, or None for system)
            message_id: Optional explicit UUID (used to align events and DB rows)
            message_type: Type of message (text, image, file, audio, video)
            channel_message_id: Original channel message ID (for deduplication)
            raw_payload: Full original payload from channel
            metadata: Additional metadata

        Returns:
            Created Message
        """
        obj_in = {
            "conversation_id": conversation_id,
            "sender_type": sender_type,
            "sender_id": sender_id,
            "message_type": message_type,
            "content": content,
            "channel_message_id": channel_message_id,
            "raw_payload": raw_payload or {},
            "extra_data": metadata or {}
        }
        if message_id is not None:
            obj_in["id"] = message_id
        return await self.create(session, obj_in)

    async def get_by_conversation(
        self,
        session: AsyncSession,
        conversation_id: UUID,
        skip: int = 0,
        limit: int = 100
    ) -> List[Message]:
        """
        Get all messages for a conversation.

        Args:
            session: Async database session
            conversation_id: Conversation UUID
            skip: Pagination offset
            limit: Page size

        Returns:
            List of messages ordered by created_at
        """
        from sqlalchemy import select

        result = await session.execute(
            select(Message)
            .where(Message.conversation_id == conversation_id)
            .order_by(Message.created_at.asc(), Message.id.asc())
            .offset(skip)
            .limit(limit)
        )
        return list(result.scalars().all())

    async def get_latest(
        self,
        session: AsyncSession,
        conversation_id: UUID,
        limit: int = 10
    ) -> List[Message]:
        """
        Get latest messages for a conversation.

        Args:
            session: Async database session
            conversation_id: Conversation UUID
            limit: Number of messages to retrieve

        Returns:
            List of latest messages
        """
        from sqlalchemy import select

        result = await session.execute(
            select(Message)
            .where(Message.conversation_id == conversation_id)
            .order_by(Message.created_at.desc())
            .limit(limit)
        )
        return result.scalars().all()

    async def exists_channel_message(
        self,
        session: AsyncSession,
        channel_message_id: str,
        conversation_id: UUID
    ) -> bool:
        """
        Check if a channel message already exists (deduplication).

        Args:
            session: Async database session
            channel_message_id: Original message ID from channel
            conversation_id: Conversation UUID

        Returns:
            True if exists, False otherwise
        """
        result = await session.execute(
            select(Message.id).where(
                Message.channel_message_id == channel_message_id,
                Message.conversation_id == conversation_id
            )
        )
        return result.scalar_one_or_none() is not None


# Singleton instance
message = CRUDMessage()
