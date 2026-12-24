"""
Health Check Endpoints

Provides liveness/readiness probes for Kubernetes and local smoke checks.
Responses never include raw exception details.
"""

import time

import psutil
from fastapi import APIRouter, Depends, HTTPException, status
from fastapi.responses import JSONResponse
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import get_db
from app.core.logging_config import get_logger

logger = get_logger(__name__)
router = APIRouter()


@router.get("/health", tags=["health"])
async def health_check(db: AsyncSession = Depends(get_db)):
    """
    Liveness/health probe.

    Checks database connectivity and basic host resource pressure.
    Returns 200 when healthy, 503 when the database is down or the host is
    under severe CPU/memory pressure. Never exposes internal error strings.
    """
    start_time = time.time()
    try:
        result = await db.execute(text("SELECT 1"))
        db_healthy = result.scalar() == 1
    except Exception:
        logger.warning("Health check database query failed")
        await _safe_rollback(db)
        return JSONResponse(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            content={
                "status": "unhealthy",
                "timestamp": time.time(),
                "checks": {"database": {"status": "down"}},
                "latency_ms": round((time.time() - start_time) * 1000, 2),
            },
        )

    memory_percent = psutil.virtual_memory().percent
    cpu_percent = psutil.cpu_percent(interval=0.1)

    overall_status = "healthy"
    if not db_healthy or memory_percent > 90 or cpu_percent > 90:
        overall_status = "degraded" if db_healthy else "unhealthy"

    response = {
        "status": overall_status,
        "timestamp": time.time(),
        "checks": {
            "database": {"status": "healthy" if db_healthy else "down"},
            "system": {
                "memory_usage_percent": memory_percent,
                "cpu_usage_percent": cpu_percent,
            },
        },
        "latency_ms": round((time.time() - start_time) * 1000, 2),
    }

    if overall_status != "healthy":
        return JSONResponse(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            content=response,
        )
    return response


@router.get("/ready", tags=["health"])
async def readiness_check(db: AsyncSession = Depends(get_db)):
    """Readiness probe: verifies database connectivity only."""
    try:
        await db.execute(text("SELECT 1"))
        return {"status": "ready"}
    except Exception:
        await _safe_rollback(db)
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail={"status": "not_ready", "reason": "database_unavailable"},
        )


async def _safe_rollback(db: AsyncSession) -> None:
    """Reset a failed transaction so request teardown can commit cleanly."""
    try:
        await db.rollback()
    except Exception:  # pragma: no cover - defensive cleanup
        logger.debug("Rollback during health check failed")
