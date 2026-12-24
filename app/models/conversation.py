"""
Conversation Model

Thread of messages grouped by context.
"""

import uuid
from datetime import datetime
from typing import TYPE_CHECKING, List, Optional

from sqlalchemy import JSON, UUID, CheckConstraint, DateTime, ForeignKey, Index, String, desc
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.models.base import Base, TimestampMixin

if TYPE_CHECKING:
    from app.models.agent_metric import AgentMetric
    from app.models.channel_config import ChannelConfig
    from app.models.customer import Customer
    from app.models.message import Message
    from app.models.ticket import Ticket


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
        ForeignKey("customers.id", ondelete="CASCADE"),
        nullable=False
    )
    channel_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("channel_configs.id"),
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
