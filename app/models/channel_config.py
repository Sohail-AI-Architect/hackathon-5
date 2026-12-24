"""
Channel Config Model

Channel integration configurations.
"""

import uuid
from typing import TYPE_CHECKING, List, Optional

from sqlalchemy import JSON, UUID, Boolean, CheckConstraint, Index, Integer, String
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.models.base import Base, TimestampMixin

if TYPE_CHECKING:
    from app.models.conversation import Conversation


class ChannelConfig(Base, TimestampMixin):
    """Channel configuration model."""

    __tablename__ = "channel_configs"

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        primary_key=True,
        default=uuid.uuid4
    )

    channel_name: Mapped[str] = mapped_column(
        String,
        nullable=False,
        unique=True
    )
    config: Mapped[dict] = mapped_column(JSON, nullable=False, default=dict)
    webhook_secret: Mapped[Optional[str]] = mapped_column(String, nullable=True)
    is_active: Mapped[bool] = mapped_column(
        Boolean,
        nullable=False,
        default=True
    )
    rate_limit_per_minute: Mapped[int] = mapped_column(
        Integer,
        nullable=False,
        default=60
    )

    # Relationships
    conversations: Mapped[List["Conversation"]] = relationship(
        back_populates="channel"
    )

    __table_args__ = (
        CheckConstraint(
            "channel_name IN ('web', 'gmail', 'whatsapp')",
            name="check_channel_name"
        ),
        Index(
            'idx_channel_configs_active',
            'is_active',
            postgresql_where=(is_active == True)  # noqa: E712
        ),
    )

    def __repr__(self) -> str:
        return f"<ChannelConfig(id={self.id}, channel={self.channel_name})>"
