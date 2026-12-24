"""
Ticket CRUD Operations

Database operations for Ticket model.
"""

from datetime import datetime, timedelta, timezone
from typing import Dict, List, Optional
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import Ticket

from .base import CRUDBase


class CRUDTicket(CRUDBase):
    """CRUD operations for Ticket model."""

    def __init__(self):
        super().__init__(Ticket)

    async def create_from_conversation(
        self,
        session: AsyncSession,
        *,
        conversation_id: UUID,
        customer_id: UUID,
        priority: str = "medium",
        metadata: Optional[Dict] = None,
        sla_hours: int = 24
    ) -> Ticket:
        """
        Create a ticket from a conversation.

        Args:
            session: Async database session
            conversation_id: Conversation UUID
            customer_id: Customer UUID
            priority: Ticket priority (low, medium, high, critical)
            metadata: Optional metadata
            sla_hours: SLA deadline in hours from now

        Returns:
            Created Ticket
        """
        sla_deadline = datetime.now(timezone.utc) + timedelta(hours=sla_hours)

        obj_in = {
            "conversation_id": conversation_id,
            "customer_id": customer_id,
            "priority": priority,
            "status": "open",
            "sla_deadline": sla_deadline,
            "extra_data": metadata or {}
        }

        # Update conversation status
        from app.crud import conversation
        await conversation.update_status(
            session,
            conversation_id,
            status="escalated"
        )

        return await self.create(session, obj_in)

    async def get_open_by_customer(
        self,
        session: AsyncSession,
        customer_id: UUID
    ) -> List[Ticket]:
        """
        Get open tickets for a customer.

        Args:
            session: Async database session
            customer_id: Customer UUID

        Returns:
            List of open tickets
        """
        result = await session.execute(
            select(Ticket)
            .where(
                Ticket.customer_id == customer_id,
                Ticket.status.in_(["open", "in_progress"])
            )
            .order_by(Ticket.priority.desc(), Ticket.created_at.asc())
        )
        return result.scalars().all()

    async def assign_agent(
        self,
        session: AsyncSession,
        ticket_id: UUID,
        agent_id: UUID
    ) -> Optional[Ticket]:
        """
        Assign a ticket to an agent.

        Args:
            session: Async database session
            ticket_id: Ticket UUID
            agent_id: Agent UUID (or system agent ID)

        Returns:
            Updated Ticket or None
        """
        ticket = await self.get(session, ticket_id)
        if not ticket:
            return None

        ticket = await self.update(
            session,
            ticket,
            {"assigned_agent_id": agent_id, "status": "in_progress"}
        )
        return ticket

    async def resolve(
        self,
        session: AsyncSession,
        ticket_id: UUID,
        resolution_notes: Optional[str] = None
    ) -> Optional[Ticket]:
        """
        Mark a ticket as resolved.

        Args:
            session: Async database session
            ticket_id: Ticket UUID
            resolution_notes: Optional resolution notes

        Returns:
            Updated Ticket or None
        """
        ticket = await self.get(session, ticket_id)
        if not ticket:
            return None

        update_data = {
            "status": "resolved",
            "resolved_at": datetime.now(timezone.utc)
        }

        if resolution_notes:
            update_data["extra_data"] = {
                **(ticket.extra_data or {}),
                "resolution_notes": resolution_notes,
            }

        ticket = await self.update(session, ticket, update_data)
        return ticket

    async def escalate(
        self,
        session: AsyncSession,
        ticket_id: UUID,
        reason: str
    ) -> Optional[Ticket]:
        """
        Escalate a ticket (human agent required).

        Args:
            session: Async database session
            ticket_id: Ticket UUID
            reason: Escalation reason

        Returns:
            Updated Ticket or None
        """
        ticket = await self.get(session, ticket_id)
        if not ticket:
            return None

        ticket = await self.update(
            session,
            ticket,
            {"status": "escalated", "escalation_reason": reason}
        )
        return ticket

    async def get_sla_breached(
        self,
        session: AsyncSession
    ) -> List[Ticket]:
        """
        Get tickets where SLA deadline has passed.

        Returns:
            List of SLA breached tickets
        """
        result = await session.execute(
            select(Ticket).where(
                Ticket.status.in_(["open", "in_progress"]),
                Ticket.sla_deadline < datetime.now(timezone.utc)
            )
        )
        return result.scalars().all()

    async def list_by_status(
        self,
        session: AsyncSession,
        status: str,
        skip: int = 0,
        limit: int = 100
    ) -> List[Ticket]:
        """
        List tickets by status.

        Args:
            session: Async database session
            status: Status to filter by
            skip: Pagination offset
            limit: Page size

        Returns:
            List of tickets
        """
        return await self.list(
            session,
            skip=skip,
            limit=limit,
            order_by=Ticket.created_at,
            status=status
        )


# Singleton instance
ticket = CRUDTicket()
