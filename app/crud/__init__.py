"""
CRUD Package

Exposes all CRUD operations for the application models.
"""

from app.crud.base import CRUDBase
from app.crud.customer import (
    customer,
    customer_identifier,
    CRUDCustomer,
    CRUDCustomerIdentifier
)
from app.crud.conversation import conversation, CRUDConversation
from app.crud.message import message, CRUDMessage
from app.crud.ticket import ticket, CRUDTicket
from app.crud.agent_metric import agent_metric, CRUDAgentMetric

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
]
