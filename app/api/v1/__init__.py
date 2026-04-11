# API v1 package
from fastapi import APIRouter

from app.api.v1.endpoints import health_router, channels_router

api_router = APIRouter(prefix="/api/v1")
api_router.include_router(health_router)
api_router.include_router(channels_router)

# Placeholder routers for future implementation
# These will be implemented in later steps
# from app.api.v1.endpoints import tickets, conversations, messages

__all__ = ["api_router"]
