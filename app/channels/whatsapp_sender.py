"""
WhatsApp Sender

Sends outbound messages via Twilio WhatsApp API.
"""

from __future__ import annotations

import asyncio
from typing import Any, Optional

from twilio.base.exceptions import TwilioRestException
from twilio.rest import Client

from app.channels.models import OutboundMessage
from app.core.config import settings
from app.core.database import session_scope
from app.core.logging_config import get_logger

logger = get_logger("app.channels.whatsapp_sender")


class WhatsAppSender:
    """
    Sends messages via Twilio WhatsApp.

    Requires TWILIO_ACCOUNT_SID, TWILIO_AUTH_TOKEN, and TWILIO_WHATSAPP_NUMBER.
    """

    def __init__(self) -> None:
        self.client: Any = None
        self.from_number: Optional[str] = None
        self._initialized = False

    def _initialize(self) -> bool:
        """Initialize the Twilio client lazily."""
        if self._initialized:
            return True

        required_values = {
            "TWILIO_ACCOUNT_SID": settings.TWILIO_ACCOUNT_SID,
            "TWILIO_AUTH_TOKEN": settings.TWILIO_AUTH_TOKEN,
            "TWILIO_WHATSAPP_NUMBER": settings.TWILIO_WHATSAPP_NUMBER,
        }
        missing = [name for name, value in required_values.items() if not value]
        if missing:
            logger.error("Missing Twilio environment variables", missing=missing)
            return False

        try:
            self.client = Client(settings.TWILIO_ACCOUNT_SID, settings.TWILIO_AUTH_TOKEN)
            self.from_number = settings.TWILIO_WHATSAPP_NUMBER
            self._initialized = True
            logger.info("WhatsApp sender initialized", from_number=self.from_number)
            return True
        except Exception as e:
            logger.error("Failed to initialize Twilio client", error=str(e))
            return False

    async def send(self, outbound_msg: OutboundMessage) -> bool:
        """Send a WhatsApp reply through Twilio."""
        if not self._initialize():
            logger.error("WhatsApp sender not initialized")
            return False

        try:
            customer_phone = await self._get_customer_whatsapp_number(outbound_msg.customer_id)
            if not customer_phone:
                logger.error(
                    "No WhatsApp number for customer",
                    customer_id=outbound_msg.customer_id,
                )
                return False

            to_number = customer_phone
            if not to_number.startswith("whatsapp:"):
                to_number = f"whatsapp:{to_number}"
            from_number = self.from_number or ""
            if not from_number.startswith("whatsapp:"):
                from_number = f"whatsapp:{from_number}"

            content = outbound_msg.content
            if len(content) > 4096:
                content = content[:4093] + "..."

            message = await asyncio.to_thread(
                self.client.messages.create,
                from_=from_number,
                body=content,
                to=to_number,
            )

            logger.info(
                "WhatsApp message sent",
                message_sid=message.sid,
                to=to_number,
                conversation_id=outbound_msg.conversation_id,
            )
            return True
        except TwilioRestException as e:
            logger.error(
                "Twilio API error",
                error=str(e),
                status=e.status,
                code=e.code,
                conversation_id=outbound_msg.conversation_id,
            )
            return False
        except Exception as e:
            logger.error(
                "Failed to send WhatsApp message",
                error=str(e),
                exc_info=True,
                conversation_id=outbound_msg.conversation_id,
            )
            return False

    async def _get_customer_whatsapp_number(self, customer_id: Any) -> Optional[str]:
        """Fetch the customer's primary WhatsApp phone identifier."""
        from app.crud import customer_identifier

        try:
            async with session_scope() as db:
                ident = await customer_identifier.get_primary_for_customer(
                    db,
                    customer_id=customer_id,
                    channel="whatsapp",
                )
                return ident.identifier_value if ident else None
        except Exception as e:
            logger.error(
                "Failed to fetch customer WhatsApp",
                customer_id=customer_id,
                error=str(e),
            )
            return None


# Singleton instance
whatsapp_sender = WhatsAppSender()
