"""
Knowledge Base Model

Documentation with vector embeddings for semantic search.
"""

from typing import Optional, List
from sqlalchemy.orm import Mapped, mapped_column
from sqlalchemy import String, UUID, JSON, ARRAY, CheckConstraint, Index
import uuid

from app.models.base import Base, TimestampMixin
from app.models.types import Vector


class KnowledgeBase(Base, TimestampMixin):
    """Knowledge base article with embeddings."""

    __tablename__ = "knowledge_base"

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        primary_key=True,
        default=uuid.uuid4
    )

    # Content fields
    title: Mapped[str] = mapped_column(String, nullable=False)
    content: Mapped[str] = mapped_column(String, nullable=False)
    embedding: Mapped[Optional[list[float]]] = mapped_column(
        Vector(1536),
        nullable=True
    )

    # Organization
    category: Mapped[str] = mapped_column(String, nullable=False)
    tags: Mapped[List[str]] = mapped_column(ARRAY(String), default=list)
    source_url: Mapped[Optional[str]] = mapped_column(String, nullable=True)

    # Status
    is_active: Mapped[bool] = mapped_column(
        nullable=False,
        default=True
    )
    version: Mapped[int] = mapped_column(
        nullable=False,
        default=1
    )

    __table_args__ = (
        Index(
            'idx_knowledge_base_category',
            'category',
            postgresql_where=(is_active == True)  # noqa: E712
        ),
        Index('idx_knowledge_base_tags', 'tags', postgresql_using='gin'),
        Index(
            'idx_knowledge_base_active',
            'is_active',
            postgresql_where=(is_active == True)  # noqa: E712
        ),
        Index(
            'idx_knowledge_base_embedding',
            'embedding',
            postgresql_using='ivfflat',
            postgresql_with={'lists': 100},
            postgresql_ops={'embedding': 'vector_cosine_ops'},
            postgresql_where=(is_active == True) & (embedding.isnot(None))  # noqa: E712
        ),
    )

    def __repr__(self) -> str:
        return f"<KnowledgeBase(id={self.id}, title={self.title[:50]})>"
