"""
Health Check Endpoint

Provides liveness and readiness probes for Kubernetes.
"""

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import text
import psutil
import time

from app.core.database import get_db

router = APIRouter()


@router.get("/health", tags=["health"])
async def health_check(db: AsyncSession = Depends(get_db)) -> dict:
    """
    Health check endpoint for liveness and readiness probes.

    Checks:
    - Database connectivity
    - System resources (memory, CPU)

    Returns 200 if healthy, 503 if unhealthy.
    """
    start_time = time.time()

    # Database check
    db_healthy = False
    try:
        result = await db.execute(text("SELECT 1"))
        db_healthy = result.scalar() == 1
    except Exception as e:
        return {
            "status": "unhealthy",
            "timestamp": time.time(),
            "checks": {
                "database": {"status": "down", "error": str(e)},
                "latency_ms": (time.time() - start_time) * 1000
            }
        }

    # Basic system checks
    memory_percent = psutil.virtual_memory().percent
    cpu_percent = psutil.cpu_percent(interval=0.1)

    # Determine overall health
    overall_status = "healthy"
    if not db_healthy or memory_percent > 90 or cpu_percent > 90:
        overall_status = "degraded"

    response = {
        "status": overall_status,
        "timestamp": time.time(),
        "checks": {
            "database": {"status": "healthy" if db_healthy else "down"},
            "system": {
                "memory_usage_percent": memory_percent,
                "cpu_usage_percent": cpu_percent
            }
        },
        "latency_ms": round((time.time() - start_time) * 1000, 2)
    }

    # Return 503 if not fully healthy
    if overall_status != "healthy":
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail=response
        )

    return response


@router.get("/ready", tags=["health"])
async def readiness_check(db: AsyncSession = Depends(get_db)) -> dict:
    """
    Readiness probe - checks if app is ready to serve traffic.

    Simpler than health check, only verifies database connectivity.
    """
    try:
        await db.execute(text("SELECT 1"))
        return {"status": "ready"}
    except Exception:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail={"status": "not_ready", "reason": "database_unavailable"}
        )
