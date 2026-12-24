"""
Customer Identifier Model

Channel-specific identifiers linked to a customer.
"""

import uuid
from datetime import datetime
from typing import TYPE_CHECKING

from sqlalchemy import UUID, Boolean, CheckConstraint, DateTime, ForeignKey, Index, String, func
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.models.base import Base

if TYPE_CHECKING:
    from app.models.customer import Customer


class CustomerIdentifier(Base):
    """Customer identifier for a specific channel."""

    __tablename__ = "customer_identifiers"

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

    # Identifier fields
    identifier_type: Mapped[str] = mapped_column(String, nullable=False)
    identifier_value: Mapped[str] = mapped_column(String, nullable=False)
    channel: Mapped[str] = mapped_column(String, nullable=False)
    is_primary: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)

    # Timestamps
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        server_default=func.now()
    )

    # Relationships
    customer: Mapped["Customer"] = relationship(
        back_populates="identifiers"
    )

    __table_args__ = (
        # Check constraints from schema
        CheckConstraint(
            "identifier_type IN ('email', 'phone', 'whatsapp_id', 'web_user_id', 'gmail_id')",
            name="check_identifier_type"
        ),
        CheckConstraint(
            "channel IN ('web', 'gmail', 'whatsapp')",
            name="check_channel"
        ),
        # Unique constraints
        Index(
            'idx_customer_identifiers_unique',
            'customer_id',
            'identifier_type',
            'channel',
            unique=True
        ),
        # Partial unique index for primary identifiers
        Index(
            'idx_primary_identifier_unique',
            'identifier_value',
            'channel',
            unique=True,
            postgresql_where=(is_primary == True)  # noqa: E712
        ),
        # Performance indexes
        Index('idx_customer_identifiers_customer_id', 'customer_id'),
        Index(
            'idx_customer_identifiers_lookup',
            'identifier_type',
            'identifier_value',
            'channel'
        ),
        Index(
            'idx_customer_identifiers_channel',
            'channel',
            'is_primary'
        ),
    )

    def __repr__(self) -> str:
        return f"<CustomerIdentifier(id={self.id}, type={self.identifier_type}, channel={self.channel})>"
