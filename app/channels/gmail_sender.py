"""
Gmail Sender

Sends outbound messages via Gmail API using OAuth credentials stored as JSON.
"""

from __future__ import annotations

import asyncio
import base64
from email.mime.text import MIMEText
from typing import Any, Optional

from googleapiclient.discovery import build
from googleapiclient.errors import HttpError

from app.channels.gmail import load_gmail_credentials
from app.channels.models import OutboundMessage
from app.core.config import settings
from app.core.database import session_scope
from app.core.logging_config import get_logger

logger = get_logger("app.channels.gmail_sender")


class GmailSender:
    """
    Sends emails via Gmail API.

    Requires OAuth2 credentials with gmail.send scope stored in
    settings.GMAIL_TOKEN_FILE (JSON). Blocking Google SDK calls run in worker
    threads so they do not block the event loop.
    """

    def __init__(self) -> None:
        self.service: Any = None
        self.creds: Any = None
        self.sender_email: Optional[str] = None
        self._initialized = False

    def _initialize(self) -> bool:
        """Initialize Gmail send service (synchronous; call via to_thread)."""
        if self._initialized:
            return True

        self.creds = load_gmail_credentials()
        if not self.creds:
            logger.error("Gmail token not found or invalid. Run authentication first.")
            return False

        try:
            self.service = build("gmail", "v1", credentials=self.creds)
            profile = self.service.users().getProfile(userId="me").execute()
            self.sender_email = profile.get("emailAddress") or settings.DEFAULT_SENDER_EMAIL
            self._initialized = True
            logger.info("Gmail sender initialized", sender_email=self.sender_email)
            return True
        except Exception as e:
            logger.error("Failed to initialize Gmail sender", error=str(e))
            return False

    async def send(self, outbound_msg: OutboundMessage) -> bool:
        """Send an email reply via Gmail API."""
        if not await asyncio.to_thread(self._initialize):
            logger.error("Gmail sender not initialized")
            return False

        try:
            customer_email = await self._get_customer_email(outbound_msg.customer_id)
            if not customer_email:
                logger.error("No email for customer", customer_id=outbound_msg.customer_id)
                return False

            subject = f"Re: {self._infer_subject(outbound_msg.content)}"
            message = MIMEText(outbound_msg.content, "plain", "utf-8")
            message["to"] = customer_email
            message["from"] = self.sender_email
            message["subject"] = subject

            raw_message = base64.urlsafe_b64encode(message.as_bytes()).decode("utf-8")
            send_result = await asyncio.to_thread(
                lambda: self.service.users()
                .messages()
                .send(userId="me", body={"raw": raw_message})
                .execute()
            )

            logger.info(
                "Email sent",
                message_id=send_result.get("id"),
                to=customer_email,
                conversation_id=outbound_msg.conversation_id,
            )
            return True
        except HttpError as e:
            logger.error(
                "Gmail API error",
                error=str(e),
                conversation_id=outbound_msg.conversation_id,
            )
            return False
        except Exception as e:
            logger.error(
                "Failed to send email",
                error=str(e),
                exc_info=True,
                conversation_id=outbound_msg.conversation_id,
            )
            return False

    async def _get_customer_email(self, customer_id: Any) -> Optional[str]:
        """Fetch the customer's primary email identifier from the database."""
        from app.crud import customer_identifier

        try:
            async with session_scope() as db:
                ident = await customer_identifier.get_primary_for_customer(
                    db,
                    customer_id=customer_id,
                    channel="gmail",
                )
                return ident.identifier_value if ident else None
        except Exception as e:
            logger.error(
                "Failed to fetch customer email",
                customer_id=customer_id,
                error=str(e),
            )
            return None

    def _infer_subject(self, content: str) -> str:
        """Infer a reply subject from the first line of the response."""
        lines = content.split("\n")
        first_line = lines[0].strip() if lines else ""
        if first_line and len(first_line) < 100:
            return first_line
        return "Your Support Request"


# Singleton instance
gmail_sender = GmailSender()
