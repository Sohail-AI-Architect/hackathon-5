"""
Message Model

Individual message within a conversation.
"""

import uuid
from typing import TYPE_CHECKING, Optional

from sqlalchemy import JSON, UUID, CheckConstraint, ForeignKey, Index, String, desc
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.models.base import Base, TimestampMixin

if TYPE_CHECKING:
    from app.models.agent_metric import AgentMetric
    from app.models.conversation import Conversation


class Message(Base, TimestampMixin):
    """Message model representing an individual message."""

    __tablename__ = "messages"

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        primary_key=True,
        default=uuid.uuid4
    )

    # Foreign keys
    conversation_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("conversations.id", ondelete="CASCADE"),
        nullable=False
    )

    # Sender information (NULL for system messages)
    sender_type: Mapped[str] = mapped_column(String, nullable=False)
    sender_id: Mapped[Optional[uuid.UUID]] = mapped_column(
        UUID(as_uuid=True),
        nullable=True
    )

    # Message content
    channel_message_id: Mapped[Optional[str]] = mapped_column(
        String,
        nullable=True
    )
    message_type: Mapped[str] = mapped_column(
        String,
        nullable=False,
        default="text"
    )
    content: Mapped[str] = mapped_column(String, nullable=False)
    raw_payload: Mapped[Optional[dict]] = mapped_column(JSON, default=dict)
    extra_data: Mapped[Optional[dict]] = mapped_column("metadata", JSON, default=dict)

    # Relationships
    conversation: Mapped["Conversation"] = relationship(
        back_populates="messages"
    )
    agent_metric: Mapped[Optional["AgentMetric"]] = relationship(
        back_populates="message"
    )

    __table_args__ = (
        CheckConstraint(
            "sender_type IN ('customer', 'agent', 'system')",
            name="check_sender_type"
        ),
        CheckConstraint(
            "message_type IN ('text', 'image', 'file', 'audio', 'video')",
            name="check_message_type"
        ),
        Index('idx_messages_conversation_id', 'conversation_id'),
        Index(desc('created_at')),
        Index('idx_messages_sender_type', 'sender_type'),
        Index(
            'idx_messages_channel_message_id',
            'channel_message_id',
            postgresql_where=(channel_message_id.isnot(None))
        ),
    )

    def __repr__(self) -> str:
        return f"<Message(id={self.id}, type={self.message_type}, sender={self.sender_type})>"
