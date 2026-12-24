# API v1 package
from fastapi import APIRouter

from app.api.v1.endpoints import channels_router, conversations_router, health_router

api_router = APIRouter(prefix="/api/v1")
api_router.include_router(health_router)
api_router.include_router(channels_router)
api_router.include_router(conversations_router, prefix="/conversations")

__all__ = ["api_router"]
