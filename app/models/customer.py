"""
Customer Model

Core customer information.
"""

from typing import Optional, List
from sqlalchemy.orm import Mapped, mapped_column, relationship
from sqlalchemy import String, UUID, JSON, Index, desc
import uuid

from app.models.base import Base, TimestampMixin


class Customer(Base, TimestampMixin):
    """Customer model representing core customer data."""

    __tablename__ = "customers"

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        primary_key=True,
        default=uuid.uuid4
    )

    # JSONB metadata for flexible additional data
    # Using 'extra_data' as attribute name to avoid conflict with Base.metadata
    extra_data: Mapped[Optional[dict]] = mapped_column(JSON, name="metadata", default=dict)

    # Relationships
    identifiers: Mapped[List["CustomerIdentifier"]] = relationship(
        back_populates="customer",
        cascade="all, delete-orphan"
    )
    conversations: Mapped[List["Conversation"]] = relationship(
        back_populates="customer"
    )
    tickets: Mapped[List["Ticket"]] = relationship(
        back_populates="customer"
    )

    __table_args__ = (
        Index('idx_customers_created_at', desc('created_at')),
    )

    def __repr__(self) -> str:
        return f"<Customer(id={self.id})>"
