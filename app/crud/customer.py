"""
Customer CRUD Operations

Database operations for Customer and CustomerIdentifier models.
"""

from typing import Any, Dict, List, Optional
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import Customer, CustomerIdentifier

from .base import CRUDBase


class CRUDCustomer(CRUDBase):
    """CRUD operations specifically for Customer model."""

    def __init__(self):
        super().__init__(Customer)

    async def create_with_identifier(
        self,
        session: AsyncSession,
        obj_in: Optional[Dict[str, Any]] = None,
        identifier_type: Optional[str] = None,
        identifier_value: Optional[str] = None,
        channel: Optional[str] = None,
        is_primary: bool = True,
        metadata: Optional[Dict] = None
    ) -> Customer:
        """
        Create a customer with an initial identifier.

        Args:
            session: Async database session
            obj_in: Customer data (excluding metadata/extra_data)
            identifier_type: Type of identifier
            identifier_value: The actual identifier value
            channel: Channel (web, gmail, whatsapp)
            is_primary: Whether this is the primary identifier
            metadata: Optional metadata dict (stored in extra_data column)

        Returns:
            Created Customer with identifier
        """
        # Prepare obj_in, mapping metadata → extra_data
        if obj_in is None:
            obj_in = {}
        if metadata:
            obj_in["extra_data"] = metadata

        # Create customer
        customer = await self.create(session, obj_in)

        # Create identifier
        identifier = CustomerIdentifier(
            customer_id=customer.id,
            identifier_type=identifier_type,
            identifier_value=identifier_value,
            channel=channel,
            is_primary=is_primary
        )
        session.add(identifier)
        await session.flush()
        await session.refresh(customer)

        return customer

    async def get_by_identifier(
        self,
        session: AsyncSession,
        identifier_type: str,
        identifier_value: str,
        channel: str
    ) -> Optional[Customer]:
        """
        Get customer by their identifier.

        Args:
            session: Async database session
            identifier_type: Type of identifier
            identifier_value: Identifier value
            channel: Channel

        Returns:
            Customer or None if not found
        """
        result = await session.execute(
            select(Customer)
            .join(CustomerIdentifier)
            .where(
                CustomerIdentifier.identifier_type == identifier_type,
                CustomerIdentifier.identifier_value == identifier_value,
                CustomerIdentifier.channel == channel
            )
        )
        return result.scalar_one_or_none()

    async def add_identifier(
        self,
        session: AsyncSession,
        customer_id: UUID,
        identifier_type: str,
        identifier_value: str,
        channel: str,
        is_primary: bool = False
    ) -> CustomerIdentifier:
        """
        Add a new identifier to an existing customer.

        Args:
            session: Async database session
            customer_id: Customer UUID
            identifier_type: Type of identifier
            identifier_value: Identifier value
            channel: Channel
            is_primary: Whether this is primary

        Returns:
            Created CustomerIdentifier
        """
        identifier = CustomerIdentifier(
            customer_id=customer_id,
            identifier_type=identifier_type,
            identifier_value=identifier_value,
            channel=channel,
            is_primary=is_primary
        )
        session.add(identifier)
        await session.flush()
        await session.refresh(identifier)
        return identifier

    async def list_by_channel(
        self,
        session: AsyncSession,
        channel: str,
        skip: int = 0,
        limit: int = 100
    ) -> List[Customer]:
        """
        List customers that have identifiers for a specific channel.

        Args:
            session: Async database session
            channel: Channel to filter by
            skip: Pagination offset
            limit: Page size

        Returns:
            List of customers
        """
        result = await session.execute(
            select(Customer)
            .join(CustomerIdentifier)
            .where(CustomerIdentifier.channel == channel)
            .distinct()
            .offset(skip)
            .limit(limit)
            .order_by(Customer.created_at.desc())
        )
        return result.scalars().all()


# Singleton instance
customer = CRUDCustomer()


class CRUDCustomerIdentifier(CRUDBase):
    """CRUD operations for CustomerIdentifier model."""

    def __init__(self):
        super().__init__(CustomerIdentifier)

    async def find_by_type_value(
        self,
        session: AsyncSession,
        identifier_type: str,
        identifier_value: str,
    ) -> Optional[CustomerIdentifier]:
        """Find any identifier matching type+value across all channels."""
        result = await session.execute(
            select(CustomerIdentifier)
            .where(
                CustomerIdentifier.identifier_type == identifier_type,
                CustomerIdentifier.identifier_value == identifier_value,
            )
            .order_by(CustomerIdentifier.created_at.asc())
            .limit(1)
        )
        return result.scalar_one_or_none()

    async def get_by_value(
        self,
        session: AsyncSession,
        identifier_value: str,
        channel: str
    ) -> Optional[CustomerIdentifier]:
        """
        Get identifier by value and channel.

        Args:
            session: Async database session
            identifier_value: The identifier value
            channel: Channel

        Returns:
            CustomerIdentifier or None
        """
        result = await session.execute(
            select(CustomerIdentifier).where(
                CustomerIdentifier.identifier_value == identifier_value,
                CustomerIdentifier.channel == channel
            )
        )
        return result.scalar_one_or_none()

    async def get_primary_for_customer(
        self,
        session: AsyncSession,
        customer_id: UUID,
        channel: Optional[str] = None
    ) -> Optional[CustomerIdentifier]:
        """
        Get primary identifier(s) for a customer.

        Args:
            session: Async database session
            customer_id: Customer UUID
            channel: Optional channel filter

        Returns:
            Primary CustomerIdentifier or None
        """
        query = select(CustomerIdentifier).where(
            CustomerIdentifier.customer_id == customer_id,
            CustomerIdentifier.is_primary == True  # noqa: E712
        )

        if channel:
            query = query.where(CustomerIdentifier.channel == channel)

        result = await session.execute(query)
        return result.scalar_one_or_none()


# Singleton instance
customer_identifier = CRUDCustomerIdentifier()
