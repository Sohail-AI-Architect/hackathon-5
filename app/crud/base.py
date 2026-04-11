"""
Base CRUD Operations

Generic CRUD operations that can be reused across all models.
"""

from typing import Any, Dict, Generic, List, Optional, Type, TypeVar
from sqlalchemy import select, update, delete, func
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import MappedColumn
from uuid import UUID

ModelType = TypeVar("ModelType")


class CRUDBase:
    """
    Base CRUD class with common database operations.

    Generic class that can be instantiated with any SQLAlchemy model.
    """

    def __init__(self, model: Type[ModelType]):
        self.model = model

    async def create(
        self,
        session: AsyncSession,
        obj_in: Dict[str, Any]
    ) -> ModelType:
        """
        Create a new record.

        Args:
            session: Async database session
            obj_in: Dictionary of values to create the record

        Returns:
            Created model instance
        """
        db_obj = self.model(**obj_in)
        session.add(db_obj)
        await session.flush()
        await session.refresh(db_obj)
        return db_obj

    async def get(
        self,
        session: AsyncSession,
        id: UUID
    ) -> Optional[ModelType]:
        """
        Get a single record by ID.

        Args:
            session: Async database session
            id: UUID of the record

        Returns:
            Model instance or None if not found
        """
        result = await session.execute(
            select(self.model).where(self.model.id == id)
        )
        return result.scalar_one_or_none()

    async def update(
        self,
        session: AsyncSession,
        db_obj: ModelType,
        obj_in: Dict[str, Any]
    ) -> ModelType:
        """
        Update an existing record.

        Args:
            session: Async database session
            db_obj: Existing model instance to update
            obj_in: Dictionary of values to update

        Returns:
            Updated model instance
        """
        for field, value in obj_in.items():
            if hasattr(db_obj, field):
                setattr(db_obj, field, value)
        await session.flush()
        await session.refresh(db_obj)
        return db_obj

    async def delete(
        self,
        session: AsyncSession,
        id: UUID
    ) -> bool:
        """
        Delete a record by ID.

        Args:
            session: Async database session
            id: UUID of the record to delete

        Returns:
            True if deleted, False if not found
        """
        result = await session.execute(
            delete(self.model).where(self.model.id == id)
        )
        return result.rowcount > 0

    async def list(
        self,
        session: AsyncSession,
        *,
        skip: int = 0,
        limit: int = 100,
        order_by: Optional[MappedColumn] = None,
        **filters: Any
    ) -> List[ModelType]:
        """
        List records with optional filters and pagination.

        Args:
            session: Async database session
            skip: Number of records to skip (pagination offset)
            limit: Maximum number of records to return
            order_by: Column to order by (default: created_at DESC)
            **filters: Field=value pairs to filter by

        Returns:
            List of model instances
        """
        query = select(self.model)

        # Apply filters
        for field, value in filters.items():
            if hasattr(self.model, field) and value is not None:
                query = query.where(getattr(self.model, field) == value)

        # Default ordering by created_at DESC
        if order_by is not None:
            query = query.order_by(order_by.desc())
        else:
            query = query.order_by(self.model.created_at.desc())

        # Apply pagination
        query = query.offset(skip).limit(limit)

        result = await session.execute(query)
        return result.scalars().all()

    async def count(
        self,
        session: AsyncSession,
        **filters: Any
    ) -> int:
        """
        Count records matching filters.

        Args:
            session: Async database session
            **filters: Field=value pairs to filter by

        Returns:
            Count of matching records
        """
        query = select(func.count()).select_from(self.model)

        for field, value in filters.items():
            if hasattr(self.model, field) and value is not None:
                query = query.where(getattr(self.model, field) == value)

        result = await session.execute(query)
        return result.scalar_one()
