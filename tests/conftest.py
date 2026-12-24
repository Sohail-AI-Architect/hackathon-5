"""Shared pytest configuration and fixtures.

Environment variables are populated with safe test-only values before any
application module is imported so Settings validation never needs real secrets.
"""

from __future__ import annotations

import os

# Safe test defaults must be set before importing app modules.
os.environ.setdefault("APP_ENV", "test")
os.environ.setdefault("DEBUG", "false")
os.environ.setdefault("LOG_LEVEL", "WARNING")
os.environ.setdefault(
    "DATABASE_URL", "postgresql+asyncpg://test_user:test_password@localhost:5432/test_db"
)
if os.environ.get("TEST_DATABASE_URL"):
    os.environ["DATABASE_URL"] = os.environ["TEST_DATABASE_URL"]
os.environ.setdefault("OPENROUTER_API_KEY", "test-openrouter-key")
os.environ.setdefault("OPENROUTER_BASE_URL", "https://openrouter.ai/api/v1")
os.environ.setdefault("OPENROUTER_HTTP_REFERER", "http://localhost:8000")
os.environ.setdefault("OPENROUTER_X_TITLE", "Customer Success Digital FTE")
os.environ.setdefault("LLM_MODEL", "openrouter/auto")
os.environ.setdefault("EMBEDDING_MODEL", "text-embedding-3-small")
os.environ.setdefault("KAFKA_BOOTSTRAP_SERVERS", "localhost:9092")
os.environ.setdefault("KAFKA_GROUP_ID", "customer-success-worker")
os.environ.setdefault("CORS_ORIGINS", "http://localhost:3000,http://localhost:8000")
os.environ.setdefault("ALLOWED_HOSTS", "localhost,127.0.0.1,testserver")
os.environ.setdefault("TWILIO_ACCOUNT_SID", "test-twilio-account-sid")
os.environ.setdefault("TWILIO_AUTH_TOKEN", "test-twilio-auth-token")
os.environ.setdefault("TWILIO_WHATSAPP_NUMBER", "+14155238886")
os.environ.setdefault("DEFAULT_SENDER_EMAIL", "support@example.com")

import pytest  # noqa: E402
from httpx import ASGITransport, AsyncClient  # noqa: E402

from app.core.database import dispose_engine, get_db  # noqa: E402
from main import app  # noqa: E402


@pytest.fixture(autouse=True)
async def _cleanup_after_test():
    """Reset dependency overrides and dispose pooled connections per test loop."""
    yield
    app.dependency_overrides.clear()
    await dispose_engine()


@pytest.fixture
async def client():
    """Async HTTP client bound directly to the FastAPI ASGI app."""
    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://testserver") as ac:
        yield ac


def override_get_db(fake_db):
    """Build a FastAPI dependency override yielding a fake database session."""

    async def _override():
        yield fake_db

    app.dependency_overrides[get_db] = _override
