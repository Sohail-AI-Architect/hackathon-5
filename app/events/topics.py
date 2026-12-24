"""
Kafka Topics Configuration

Centralized topic definitions for the event streaming architecture.
"""

from dataclasses import dataclass
from typing import Tuple


@dataclass(frozen=True)
class KafkaTopic:
    """Kafka topic configuration."""
    name: str
    partitions: int
    replication_factor: int
    description: str


class KafkaTopics:
    """
    All Kafka topics used in the system.

    Topics:
    - messages.inbound: New messages from channels (web, gmail, whatsapp)
    - messages.outbound: Outgoing messages to channels
    - tickets.events: Ticket lifecycle events (created, updated, resolved, escalated)
    - agent.metrics: AI agent performance metrics
    """

    # Inbound messages from all channels
    MESSAGES_INBOUND = KafkaTopic(
        name="messages.inbound",
        partitions=3,
        replication_factor=1,
        description="Incoming messages from all channels (web, gmail, whatsapp)"
    )

    # Outbound messages to channels
    MESSAGES_OUTBOUND = KafkaTopic(
        name="messages.outbound",
        partitions=3,
        replication_factor=1,
        description="Outgoing messages to be sent via channels"
    )

    # Ticket events
    TICKETS_EVENTS = KafkaTopic(
        name="tickets.events",
        partitions=3,
        replication_factor=1,
        description="Ticket lifecycle events (created, updated, resolved, escalated)"
    )

    # Agent performance metrics
    AGENT_METRICS = KafkaTopic(
        name="agent.metrics",
        partitions=3,
        replication_factor=1,
        description="AI agent performance metrics (latency, tokens, confidence)"
    )

    @classmethod
    def get_all_topics(cls) -> Tuple[KafkaTopic, ...]:
        """Get all defined topics."""
        return (
            cls.MESSAGES_INBOUND,
            cls.MESSAGES_OUTBOUND,
            cls.TICKETS_EVENTS,
            cls.AGENT_METRICS,
        )

    @classmethod
    def get_topic_name(cls, topic: KafkaTopic) -> str:
        """Get topic name from KafkaTopic object."""
        return topic.name


# Event types for each topic
class EventTypes:
    """Event type constants."""

    # Message events
    MESSAGE_RECEIVED = "message.received"
    MESSAGE_PROCESSED = "message.processed"
    MESSAGE_SENT = "message.sent"

    # Ticket events
    TICKET_CREATED = "ticket.created"
    TICKET_UPDATED = "ticket.updated"
    TICKET_RESOLVED = "ticket.resolved"
    TICKET_ESCALATED = "ticket.escalated"
    TICKET_ASSIGNED = "ticket.assigned"

    # Agent events
    AGENT_METRIC_COLLECTED = "agent.metric.collected"
