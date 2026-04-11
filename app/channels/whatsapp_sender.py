"""
WhatsApp Sender

Sends outbound messages via Twilio WhatsApp API.
"""

import logging
from typing import Optional
from twilio.rest import Client
from twilio.base.exceptions import TwilioRestException

from app.core.config import settings
from app.channels.models import OutboundMessage
from app.core.logging_config import get_logger

logger = get_logger(__name__)


class WhatsAppSender:
    """
    Sends messages via Twilio WhatsApp.

    Requires:
    - TWILIO_ACCOUNT_SID
    - TWILIO_AUTH_TOKEN
    - TWILIO_WHATSAPP_NUMBER (e.g., +14155238886 for sandbox)
    """

    def __init__(self):
        self.client = None
        self.from_number = None
        self._initialized = False

    def _initialize(self) -> bool:
        """Initialize Twilio client (lazy)."""
        if self._initialized:
            return True

        required_env_vars = [
            "TWILIO_ACCOUNT_SID",
            "TWILIO_AUTH_TOKEN",
            "TWILIO_WHATSAPP_NUMBER"
        ]

        missing = [var for var in required_env_vars if not settings.__dict__.get(var)]
        if missing:
            logger.error("Missing Twilio environment variables", missing=missing)
            return False

        try:
            self.client = Client(
                settings.TWILIO_ACCOUNT_SID,
                settings.TWILIO_AUTH_TOKEN
            )
            self.from_number = settings.TWILIO_WHATSAPP_NUMBER
            self._initialized = True
            logger.info("WhatsApp sender initialized", from_number=self.from_number)
            return True
        except Exception as e:
            logger.error("Failed to initialize Twilio client", error=str(e))
            return False

    async def send(self, outbound_msg: OutboundMessage) -> bool:
        """
        Send message via Twilio WhatsApp.

        Args:
            outbound_msg: Normalized outbound message

        Returns:
            True if sent successfully, False otherwise
        """
        if not self._initialize():
            logger.error("WhatsApp sender not initialized")
            return False

        try:
            # Get customer's WhatsApp number from database
            customer_phone = await self._get_customer_whatsapp_number(
                outbound_msg.customer_id
            )

            if not customer_phone:
                logger.error(
                    "No WhatsApp number for customer",
                    customer_id=outbound_msg.customer_id
                )
                return False

            # Format WhatsApp numbers (Twilio requires whatsapp: prefix)
            to_number = f"whatsapp:{customer_phone}"
            from_number = f"whatsapp:{self.from_number}"

            # Truncate message if too long (WhatsApp has limits)
            content = outbound_msg.content
            if len(content) > 4096:  # WhatsApp character limit
                content = content[:4093] + "..."

            # Send via Twilio API
            message = self.client.messages.create(
                from_=from_number,
                body=content,
                to=to_number
            )

            logger.info(
                "WhatsApp message sent",
                message_sid=message.sid,
                to=to_number,
                conversation_id=outbound_msg.conversation_id
            )
            return True

        except TwilioRestException as e:
            logger.error(
                "Twilio API error",
                error=str(e),
                status=e.status,
                code=e.code,
                conversation_id=outbound_msg.conversation_id
            )
            return False
        except Exception as e:
            logger.error(
                "Failed to send WhatsApp message",
                error=str(e),
                exc_info=True,
                conversation_id=outbound_msg.conversation_id
            )
            return False

    async def _get_customer_whatsapp_number(self, customer_id: str) -> Optional[str]:
        """
        Fetch customer's WhatsApp number from database.

        Args:
            customer_id: Customer UUID

        Returns:
            Phone number string or None
        """
        from app.crud import customer_identifier
        from app.core.database import get_db

        async for db in get_db():
            try:
                # Find primary phone identifier for customer
                ident = await customer_identifier.get_primary_for_customer(
                    db,
                    customer_id=customer_id,
                    channel="whatsapp"
                )
                if ident:
                    return ident.identifier_value
                return None
            except Exception as e:
                logger.error(
                    "Failed to fetch customer WhatsApp",
                    customer_id=customer_id,
                    error=str(e)
                )
                return None


# Singleton instance
whatsapp_sender = WhatsAppSender()
