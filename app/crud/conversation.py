"""
Conversation CRUD Operations

Database operations for Conversation model.
"""

from typing import Dict, List, Optional
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import Conversation

from .base import CRUDBase


class CRUDConversation(CRUDBase):
    """CRUD operations for Conversation model."""

    def __init__(self):
        super().__init__(Conversation)

    async def create_with_customer(
        self,
        session: AsyncSession,
        *,
        customer_id: UUID,
        channel_id: UUID,
        subject: Optional[str] = None,
        metadata: Optional[Dict] = None
    ) -> Conversation:
        """
        Create a new conversation with customer and channel.

        Args:
            session: Async database session
            customer_id: UUID of the customer
            channel_id: UUID of the channel config
            subject: Optional conversation subject
            metadata: Optional metadata dictionary

        Returns:
            Created Conversation
        """
        obj_in = {
            "customer_id": customer_id,
            "channel_id": channel_id,
            "subject": subject,
            "extra_data": metadata or {}
        }
        return await self.create(session, obj_in)

    async def get_by_customer(
        self,
        session: AsyncSession,
        customer_id: UUID,
        skip: int = 0,
        limit: int = 50
    ) -> List[Conversation]:
        """
        Get all conversations for a customer.

        Args:
            session: Async database session
            customer_id: Customer UUID
            skip: Pagination offset
            limit: Page size

        Returns:
            List of conversations
        """
        return await self.list(
            session,
            skip=skip,
            limit=limit,
            order_by=Conversation.created_at,
            customer_id=customer_id
        )

    async def get_open_by_customer(
        self,
        session: AsyncSession,
        customer_id: UUID
    ) -> List[Conversation]:
        """Get non-closed conversations for a customer, most recent first."""
        result = await session.execute(
            select(Conversation)
            .where(
                Conversation.customer_id == customer_id,
                Conversation.status.in_(["active", "pending", "escalated"])
            )
            .order_by(Conversation.updated_at.desc())
        )
        return result.scalars().all()

    async def get_active_by_customer(
        self,
        session: AsyncSession,
        customer_id: UUID
    ) -> List[Conversation]:
        """
        Get active conversations for a customer.

        Args:
            session: Async database session
            customer_id: Customer UUID

        Returns:
            List of active conversations
        """
        result = await session.execute(
            select(Conversation)
            .where(
                Conversation.customer_id == customer_id,
                Conversation.status == "active"
            )
            .order_by(Conversation.updated_at.desc())
        )
        return result.scalars().all()

    async def update_status(
        self,
        session: AsyncSession,
        conversation_id: UUID,
        status: str,
        closed_at: Optional[bool] = False
    ) -> Optional[Conversation]:
        """
        Update conversation status.

        Args:
            session: Async database session
            conversation_id: Conversation UUID
            status: New status (active, closed, escalated, pending)
            closed_at: If True, set closed_at to current time when status is 'closed'

        Returns:
            Updated Conversation or None
        """
        from datetime import datetime, timezone

        conversation = await self.get(session, conversation_id)
        if not conversation:
            return None

        update_data = {"status": status}

        if status == "closed" and closed_at:
            update_data["closed_at"] = datetime.now(timezone.utc)

        conversation = await self.update(session, conversation, update_data)
        return conversation

    async def get_with_latest_message(
        self,
        session: AsyncSession,
        conversation_id: UUID
    ) -> Optional[Conversation]:
        """
        Get conversation with its latest message populated.

        Args:
            session: Async database session
            conversation_id: Conversation UUID

        Returns:
            Conversation with latest message or None
        """
        from sqlalchemy.orm import selectinload

        result = await session.execute(
            select(Conversation)
            .options(selectinload(Conversation.messages))
            .where(Conversation.id == conversation_id)
            .order_by(Conversation.updated_at.desc())
        )
        conversation = result.scalar_one_or_none()

        if conversation and conversation.messages:
            # Sort messages by created_at and get latest
            conversation.messages.sort(key=lambda m: m.created_at, reverse=True)
            conversation.latest_message = conversation.messages[0] if conversation.messages else None

        return conversation


# Singleton instance
conversation = CRUDConversation()
