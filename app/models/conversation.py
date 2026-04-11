"""
Conversation Model

Thread of messages grouped by context.
"""

from datetime import datetime
from typing import Optional, List
from sqlalchemy.orm import Mapped, mapped_column, relationship
from sqlalchemy import String, UUID, JSON, CheckConstraint, Index, func, desc, DateTime
import uuid

from app.models.base import Base, TimestampMixin


class Conversation(Base, TimestampMixin):
    """Conversation model representing a thread of messages."""

    __tablename__ = "conversations"

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        primary_key=True,
        default=uuid.uuid4
    )

    # Foreign keys
    customer_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        nullable=False
    )
    channel_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        nullable=False
    )

    # Conversation fields
    subject: Mapped[Optional[str]] = mapped_column(String, nullable=True)
    status: Mapped[str] = mapped_column(String, nullable=False, default="active")
    closed_at: Mapped[Optional[datetime]] = mapped_column(
        DateTime(timezone=True),
        nullable=True
    )
    extra_data: Mapped[Optional[dict]] = mapped_column("metadata", JSON, default=dict)

    # Relationships
    customer: Mapped["Customer"] = relationship(
        back_populates="conversations"
    )
    channel: Mapped["ChannelConfig"] = relationship(
        back_populates="conversations"
    )
    messages: Mapped[List["Message"]] = relationship(
        back_populates="conversation",
        cascade="all, delete-orphan"
    )
    tickets: Mapped[List["Ticket"]] = relationship(
        back_populates="conversation"
    )
    agent_metrics: Mapped[List["AgentMetric"]] = relationship(
        back_populates="conversation"
    )

    __table_args__ = (
        CheckConstraint(
            "status IN ('active', 'closed', 'escalated', 'pending')",
            name="check_conversation_status"
        ),
        Index('idx_conversations_customer_id', 'customer_id'),
        Index('idx_conversations_channel_id', 'channel_id'),
        Index('idx_conversations_status', 'status'),
        Index(desc('updated_at')),
        Index(desc('created_at')),
    )

    def __repr__(self) -> str:
        return f"<Conversation(id={self.id}, status={self.status})>"
