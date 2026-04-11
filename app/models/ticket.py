"""
Ticket Model

LLM-generated support tickets.
"""

from datetime import datetime
from typing import Optional
from sqlalchemy.orm import Mapped, mapped_column, relationship
from sqlalchemy import String, UUID, JSON, CheckConstraint, Index, DateTime, desc, desc
import uuid

from app.models.base import Base, TimestampMixin


class Ticket(Base, TimestampMixin):
    """Ticket model for support tickets."""

    __tablename__ = "tickets"

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        primary_key=True,
        default=uuid.uuid4
    )

    # Foreign keys
    conversation_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        nullable=False
    )
    customer_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        nullable=False
    )
    assigned_agent_id: Mapped[Optional[uuid.UUID]] = mapped_column(
        UUID(as_uuid=True),
        nullable=True
    )

    # Ticket fields
    priority: Mapped[str] = mapped_column(
        String,
        nullable=False,
        default="medium"
    )
    status: Mapped[str] = mapped_column(
        String,
        nullable=False,
        default="open"
    )
    escalation_reason: Mapped[Optional[str]] = mapped_column(String, nullable=True)
    resolved_at: Mapped[Optional[datetime]] = mapped_column(
        DateTime(timezone=True),
        nullable=True
    )
    sla_deadline: Mapped[Optional[datetime]] = mapped_column(
        DateTime(timezone=True),
        nullable=True
    )
    extra_data: Mapped[Optional[dict]] = mapped_column("metadata", JSON, default=dict)

    # Relationships
    conversation: Mapped["Conversation"] = relationship(
        back_populates="tickets"
    )
    customer: Mapped["Customer"] = relationship(
        back_populates="tickets"
    )

    __table_args__ = (
        CheckConstraint(
            "priority IN ('low', 'medium', 'high', 'critical')",
            name="check_ticket_priority"
        ),
        CheckConstraint(
            "status IN ('open', 'in_progress', 'resolved', 'closed', 'escalated')",
            name="check_ticket_status"
        ),
        Index('idx_tickets_customer_id', 'customer_id'),
        Index('idx_tickets_conversation_id', 'conversation_id'),
        Index('idx_tickets_status', 'status'),
        Index('idx_tickets_priority', 'priority'),
        Index(
            'idx_tickets_assigned_agent',
            'assigned_agent_id',
            postgresql_where=(assigned_agent_id.isnot(None))
        ),
        Index(
            'idx_tickets_sla_deadline',
            'sla_deadline',
            postgresql_where=(sla_deadline.isnot(None))
        ),
        Index(desc('created_at')),
    )

    def __repr__(self) -> str:
        return f"<Ticket(id={self.id}, status={self.status}, priority={self.priority})>"
