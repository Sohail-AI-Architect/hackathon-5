"""
Async Database Connection Layer

Production-ready async SQLAlchemy setup with asyncpg driver.
"""

from app.core.config import get_settings
from sqlalchemy.ext.asyncio import AsyncSession, create_async_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.ext.declarative import declarative_base
from typing import AsyncGenerator

# Get settings (loads from .env)
settings = get_settings()
DATABASE_URL = str(settings.DATABASE_URL)

# Ensure we're using asyncpg driver
if "asyncpg" not in DATABASE_URL:
    raise ValueError("DATABASE_URL must use asyncpg driver (postgresql+asyncpg://)")

# Async engine with production-optimized pool configuration
engine = create_async_engine(
    DATABASE_URL,
    echo=False,  # Set to True for SQL debugging in development
    pool_size=20,  # Base pool size
    max_overflow=30,  # Temporary connections beyond pool_size
    pool_pre_ping=True,  # Check connection health before using
    pool_recycle=3600,  # Recycle connections after 1 hour
    pool_timeout=30,  # Timeout for acquiring connection from pool
    future=True,
)

# Async session factory
AsyncSessionLocal = sessionmaker(
    engine,
    class_=AsyncSession,
    expire_on_commit=False,  # Keep objects accessible after commit
    autoflush=False,
)

# Declarative base for models
Base = declarative_base()


async def get_db() -> AsyncGenerator[AsyncSession, None]:
    """
    FastAPI dependency that yields an async database session.

    Usage:
        @app.get("/endpoint")
        async def endpoint(db: AsyncSession = Depends(get_db)):
            ...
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


async def init_models():
    """
    Initialize database models (create tables).

    Run this on application startup in production only if needed.
    Better to use Alembic migrations in production.
    """
    async with engine.begin() as conn:
        # This will create tables defined in models
        # In production, use Alembic for migrations
        await conn.run_sync(Base.metadata.create_all)


async def dispose_engine():
    """
    Cleanup engine connections on application shutdown.
    """
    await engine.dispose()
