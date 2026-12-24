"""
Customer Success Digital FTE - Main Application

FastAPI application with structured routing and lifecycle management.
"""

import time
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.middleware.trustedhost import TrustedHostMiddleware
from fastapi.responses import JSONResponse

# Import all models to ensure they are registered with SQLAlchemy
import app.models  # noqa: F401
from app.api import api_router
from app.core.config import settings
from app.core.database import dispose_engine, init_models
from app.core.logging_config import get_logger, setup_logging

# Setup logging first
setup_logging()
logger = get_logger(__name__)


@asynccontextmanager
async def lifespan(app: FastAPI):
    """
    Application lifespan manager.

    Handles startup and shutdown events.
    """
    startup_time = time.time()
    logger.info("Starting application", version=settings.APP_VERSION)

    try:
        # Initialize database models only for local development.
        # Production deployments apply schema.sql / migrations explicitly.
        if settings.DEBUG:
            await init_models()
            logger.info("Database models initialized")

        logger.info(
            "Application startup complete",
            duration_ms=round((time.time() - startup_time) * 1000, 2),
        )
        yield
    except Exception as e:
        logger.error("Application startup failed", error=str(e), exc_info=True)
        raise
    finally:
        logger.info("Shutting down application")
        await dispose_engine()
        logger.info("Application shutdown complete")


# Create FastAPI app
app = FastAPI(
    title=settings.APP_NAME,
    version=settings.APP_VERSION,
    description="AI-powered customer success employee for multi-channel support",
    docs_url="/docs" if settings.DEBUG else None,
    redoc_url="/redoc" if settings.DEBUG else None,
    lifespan=lifespan,
)

cors_origins = settings.cors_origins_list
allowed_hosts = settings.allowed_hosts_list
if not cors_origins:
    cors_origins = ["http://localhost:3000"]
if not allowed_hosts:
    allowed_hosts = ["localhost", "127.0.0.1"]

# Security middleware: explicit host allowlist from configuration.
app.add_middleware(
    TrustedHostMiddleware,
    allowed_hosts=allowed_hosts,
)

# CORS middleware: explicit origin allowlist from configuration.
# Wildcard origins cannot be combined with credentials per the CORS spec.
allow_all_origins = "*" in cors_origins
app.add_middleware(
    CORSMiddleware,
    allow_origins=cors_origins,
    allow_credentials=not allow_all_origins,
    allow_methods=["GET", "POST", "OPTIONS"],
    allow_headers=["Content-Type", "Authorization"],
)


@app.exception_handler(Exception)
async def global_exception_handler(request: Request, exc: Exception):
    """Global exception handler with structured logging and sanitized output."""
    logger.error(
        "Unhandled exception",
        path=request.url.path,
        method=request.method,
        error=str(exc),
        exc_info=True,
    )
    return JSONResponse(
        status_code=500,
        content={
            "error": "internal_server_error",
            "message": "An unexpected error occurred",
            "timestamp": time.time(),
        },
    )


@app.get("/", tags=["root"])
async def root():
    """Root endpoint with application info."""
    return {
        "name": settings.APP_NAME,
        "version": settings.APP_VERSION,
        "status": "running",
        "docs": "/docs" if settings.DEBUG else None,
    }


# Include API routers
app.include_router(api_router)


if __name__ == "__main__":
    import uvicorn

    uvicorn.run(
        "main:app",
        host="0.0.0.0",
        port=8000,
        reload=settings.DEBUG,
        log_level=settings.LOG_LEVEL.lower(),
    )
