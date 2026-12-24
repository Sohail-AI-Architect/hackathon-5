"""
CRUD Package

Exposes all CRUD operations for the application models.
"""

from app.crud.agent_metric import CRUDAgentMetric, agent_metric
from app.crud.base import CRUDBase
from app.crud.conversation import CRUDConversation, conversation
from app.crud.customer import CRUDCustomer, CRUDCustomerIdentifier, customer, customer_identifier
from app.crud.message import CRUDMessage, message
from app.crud.ticket import CRUDTicket, ticket

__all__ = [
    "CRUDBase",
    "customer",
    "customer_identifier",
    "CRUDCustomer",
    "CRUDCustomerIdentifier",
    "conversation",
    "CRUDConversation",
    "message",
    "CRUDMessage",
    "ticket",
    "CRUDTicket",
    "agent_metric",
    "CRUDAgentMetric",
]
