"""
Agent Metric Model

Performance metrics for AI agents.
"""

import uuid
from typing import TYPE_CHECKING, Optional

from sqlalchemy import UUID, CheckConstraint, Float, ForeignKey, Index, Integer, String, desc
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.models.base import Base, TimestampMixin

if TYPE_CHECKING:
    from app.models.conversation import Conversation
    from app.models.message import Message


class AgentMetric(Base, TimestampMixin):
    """Agent performance metrics model."""

    __tablename__ = "agent_metrics"

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        primary_key=True,
        default=uuid.uuid4
    )

    # Foreign keys
    message_id: Mapped[Optional[uuid.UUID]] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("messages.id", ondelete="SET NULL"),
        nullable=True
    )
    conversation_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("conversations.id", ondelete="CASCADE"),
        nullable=False
    )

    # Metric fields
    agent_type: Mapped[str] = mapped_column(String, nullable=False)
    tokens_used: Mapped[int] = mapped_column(
        Integer,
        nullable=False
    )
    prompt_tokens: Mapped[Optional[int]] = mapped_column(
        Integer,
        nullable=True
    )
    completion_tokens: Mapped[Optional[int]] = mapped_column(
        Integer,
        nullable=True
    )
    latency_ms: Mapped[int] = mapped_column(Integer, nullable=False)
    confidence_score: Mapped[Optional[float]] = mapped_column(
        Float,
        nullable=True
    )
    model_used: Mapped[Optional[str]] = mapped_column(String, nullable=True)
    tool_calls: Mapped[int] = mapped_column(
        Integer,
        nullable=False,
        default=0
    )
    tool_response_time_ms: Mapped[Optional[int]] = mapped_column(
        Integer,
        nullable=True
    )
    error_count: Mapped[int] = mapped_column(
        Integer,
        nullable=False,
        default=0
    )

    # Relationships
    conversation: Mapped["Conversation"] = relationship(
        back_populates="agent_metrics"
    )
    message: Mapped[Optional["Message"]] = relationship(
        back_populates="agent_metric"
    )

    __table_args__ = (
        CheckConstraint(
            "agent_type IN ('openai', 'rule_based', 'human')",
            name="check_agent_type"
        ),
        CheckConstraint(
            "tokens_used >= 0",
            name="check_tokens_non_negative"
        ),
        CheckConstraint(
            "latency_ms >= 0",
            name="check_latency_non_negative"
        ),
        CheckConstraint(
            "confidence_score IS NULL OR (confidence_score >= 0 AND confidence_score <= 1)",
            name="check_confidence_range"
        ),
        Index('idx_agent_metrics_conversation_id', 'conversation_id'),
        Index(desc('created_at')),
        Index('idx_agent_metrics_agent_type', 'agent_type'),
        Index(
            'idx_agent_metrics_message_id',
            'message_id',
            postgresql_where=(message_id.isnot(None))
        ),
    )

    def __repr__(self) -> str:
        return f"<AgentMetric(id={self.id}, agent={self.agent_type}, latency={self.latency_ms}ms)>"
