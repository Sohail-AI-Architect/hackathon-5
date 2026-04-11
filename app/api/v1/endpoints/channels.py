"""
Channel Endpoints

Aggregated router for all channel-specific endpoints.
"""

from fastapi import APIRouter

from app.channels.web import router as web_router
from app.channels.whatsapp import router as whatsapp_router
from app.channels.gmail import router as gmail_router

router = APIRouter(prefix="/channels", tags=["channels"])

# Include all channel routers
router.include_router(web_router)
router.include_router(whatsapp_router)
router.include_router(gmail_router)

__all__ = ["router"]
