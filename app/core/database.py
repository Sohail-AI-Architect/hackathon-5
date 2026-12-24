"""
Async Database Connection Layer

Async SQLAlchemy setup with asyncpg, using the shared model Base so table
metadata is always registered in one place.
"""

from contextlib import asynccontextmanager
from typing import AsyncGenerator, AsyncIterator

from sqlalchemy.ext.asyncio import AsyncSession, create_async_engine
from sqlalchemy.orm import sessionmaker

from app.core.config import get_settings
from app.models.base import Base

# Get settings (loads from .env)
settings = get_settings()
DATABASE_URL = str(settings.DATABASE_URL)

# Ensure we're using the asyncpg driver
if "asyncpg" not in DATABASE_URL:
    raise ValueError("DATABASE_URL must use asyncpg driver (postgresql+asyncpg://)")

# Async engine with production-optimized pool configuration
engine = create_async_engine(
    DATABASE_URL,
    echo=False,
    pool_size=20,
    max_overflow=30,
    pool_pre_ping=True,
    pool_recycle=3600,
    pool_timeout=30,
    future=True,
)

# Async session factory
AsyncSessionLocal = sessionmaker(
    engine,
    class_=AsyncSession,
    expire_on_commit=False,
    autoflush=False,
)


@asynccontextmanager
async def session_scope() -> AsyncIterator[AsyncSession]:
    """
    Context manager for explicit, self-contained database transactions.

    Commits on normal exit, rolls back on exception, and always closes the
    session. Use this in background services/scripts; use ``get_db`` as a
    FastAPI dependency in request handlers.
    """
    session = AsyncSessionLocal()
    try:
        yield session
        await session.commit()
    except Exception:
        await session.rollback()
        raise
    finally:
        await session.close()


async def get_db() -> AsyncGenerator[AsyncSession, None]:
    """
    FastAPI dependency that yields an async database session.

    Commits on success, rolls back on exception, and always closes the session.
    """
    async with session_scope() as session:
        yield session


async def init_models() -> None:
    """
    Create all tables registered on the shared SQLAlchemy Base.

    Intended for local development and tests; production deployments apply
    schema.sql (or migrations) explicitly.
    """
    # Importing app.models registers all eight tables on Base.metadata.
    import app.models  # noqa: F401

    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)

    # Ensure required channel_configs rows exist when running without schema.sql.
    from sqlalchemy import select

    from app.models import ChannelConfig

    async with AsyncSessionLocal() as session:
        result = await session.execute(select(ChannelConfig.channel_name))
        existing = set(result.scalars().all())
        for channel_name in ("web", "gmail", "whatsapp"):
            if channel_name not in existing:
                session.add(ChannelConfig(channel_name=channel_name))
        await session.commit()


async def dispose_engine() -> None:
    """Dispose of the engine's connection pool on application shutdown."""
    await engine.dispose()
