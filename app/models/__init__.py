"""
Models Package

Imports all models to ensure they are registered with SQLAlchemy.
"""

from app.models.base import Base, TimestampMixin
from app.models.customer import Customer
from app.models.customer_identifier import CustomerIdentifier
from app.models.conversation import Conversation
from app.models.message import Message
from app.models.ticket import Ticket
from app.models.knowledge_base import KnowledgeBase
from app.models.channel_config import ChannelConfig
from app.models.agent_metric import AgentMetric
from app.models.types import Vector
from app.crud import agent_metric as agent_metric_crud

__all__ = [
    "Base",
    "TimestampMixin",
    "Customer",
    "CustomerIdentifier",
    "Conversation",
    "Message",
    "Ticket",
    "KnowledgeBase",
    "ChannelConfig",
    "AgentMetric",
    "Vector",
]
