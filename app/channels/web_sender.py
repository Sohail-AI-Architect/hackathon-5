"""
Web Sender

Handles outbound messages for web channel.

For web, the agent response is already stored in the database by the worker.
The frontend fetches responses via the API (GET /conversations/{id}/messages)
or via WebSocket/SSE streaming (to be implemented).

This sender currently handles:
- Logging the response availability
- Could trigger WebSocket push or SSE event in future
"""

import logging
from typing import Optional
from uuid import UUID

from app.channels.models import OutboundMessage
from app.core.logging_config import get_logger

logger = get_logger(__name__)


class WebSender:
    """
    Web channel sender.

    Since web responses are pulled via API (not pushed),
    this sender primarily logs the response availability.

    Future enhancements:
    - WebSocket push to connected clients
    - Server-Sent Events (SSE)
    - Push notifications
    """

    def __init__(self):
        self._initialized = True  # No external dependencies

    async def send(self, outbound_msg: OutboundMessage) -> bool:
        """
        Handle web outbound message.

        For web, the response is already saved to DB by the worker.
        This method logs and could trigger real-time push.

        Args:
            outbound_msg: Normalized outbound message

        Returns:
            True (always successful, no external dependency)
        """
        try:
            logger.info(
                "Web response ready",
                conversation_id=outbound_msg.conversation_id,
                content_length=len(outbound_msg.content),
                channel="web"
            )

            # In a full implementation, we would:
            # 1. Push to WebSocket connection for this conversation (if active)
            # 2. Send Server-Sent Events notification
            # 3. Trigger push notification if user has browser notifications
            # 4. Store event in Redis cache for quick polling

            # For now, just return success (client will fetch via API)
            return True

        except Exception as e:
            logger.error(
                "Failed to handle web response",
                error=str(e),
                exc_info=True,
                conversation_id=outbound_msg.conversation_id
            )
            return False


# Singleton instance
web_sender = WebSender()
