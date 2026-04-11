"""
Gmail Sender

Sends outbound messages via Gmail API.
"""

import base64
import logging
from email.mime.text import MIMEText
from typing import Optional

from google.oauth2.credentials import Credentials
from googleapiclient.discovery import build
from googleapiclient.errors import HttpError
import pickle
import os.path

from app.core.config import settings
from app.channels.models import OutboundMessage
from app.core.logging_config import get_logger

logger = get_logger(__name__)


class GmailSender:
    """
    Sends emails via Gmail API.

    Requires OAuth2 credentials with gmail.send scope.
    Reuses authentication from GmailService.
    """

    def __init__(self):
        self.service = None
        self.creds = None
        self.sender_email = None
        self._initialized = False

    def _initialize(self) -> bool:
        """Initialize Gmail send service."""
        if self._initialized:
            return True

        # For Gmail, we need to use the authenticated service
        # In production, we'd have a dedicated service account or stored credentials
        TOKEN_FILE = 'gmail_token.pickle'

        if not os.path.exists(TOKEN_FILE):
            logger.error("Gmail token not found. Run authentication first.")
            return False

        try:
            with open(TOKEN_FILE, 'rb') as token:
                self.creds = pickle.load(token)

            if not self.creds or not self.creds.valid:
                if self.creds and self.creds.expired and self.creds.refresh_token:
                    self.creds.refresh(Request())
                else:
                    logger.error("Gmail credentials invalid or expired")
                    return False

            # Build Gmail service
            self.service = build('gmail', 'v1', credentials=self.creds)

            # Get sender email profile
            profile = self.service.users().getProfile(userId='me').execute()
            self.sender_email = profile.get('emailAddress', settings.DEFAULT_SENDER_EMAIL)

            self._initialized = True
            logger.info("Gmail sender initialized", sender_email=self.sender_email)
            return True

        except Exception as e:
            logger.error("Failed to initialize Gmail sender", error=str(e))
            return False

    async def send(self, outbound_msg: OutboundMessage) -> bool:
        """
        Send email via Gmail API.

        Args:
            outbound_msg: Normalized outbound message

        Returns:
            True if sent successfully, False otherwise
        """
        if not self._initialize():
            logger.error("Gmail sender not initialized")
            return False

        try:
            # Get customer email from database
            customer_email = await self._get_customer_email(outbound_msg.customer_id)
            if not customer_email:
                logger.error(
                    "No email for customer",
                    customer_id=outbound_msg.customer_id
                )
                return False

            # Create email message
            subject = f"Re: {self._infer_subject(outbound_msg.content)}"

            message = MIMEText(outbound_msg.content, 'plain', 'utf-8')
            message['to'] = customer_email
            message['from'] = self.sender_email
            message['subject'] = subject

            # Encode message for Gmail API
            raw_message = base64.urlsafe_b64encode(message.as_bytes()).decode('utf-8')

            # Send via Gmail API
            send_result = self.service.users().messages().send(
                userId='me',
                body={'raw': raw_message}
            ).execute()

            logger.info(
                "Email sent",
                message_id=send_result.get('id'),
                to=customer_email,
                conversation_id=outbound_msg.conversation_id
            )
            return True

        except HttpError as e:
            logger.error(
                "Gmail API error",
                error=str(e),
                conversation_id=outbound_msg.conversation_id
            )
            return False
        except Exception as e:
            logger.error(
                "Failed to send email",
                error=str(e),
                exc_info=True,
                conversation_id=outbound_msg.conversation_id
            )
            return False

    async def _get_customer_email(self, customer_id: str) -> Optional[str]:
        """
        Fetch customer's email from database.

        Args:
            customer_id: Customer UUID

        Returns:
            Email string or None
        """
        from app.crud import customer_identifier
        from app.core.database import get_db

        async for db in get_db():
            try:
                ident = await customer_identifier.get_primary_for_customer(
                    db,
                    customer_id=customer_id,
                    channel="gmail"
                )
                if ident:
                    return ident.identifier_value
                return None
            except Exception as e:
                logger.error(
                    "Failed to fetch customer email",
                    customer_id=customer_id,
                    error=str(e)
                )
                return None

    def _infer_subject(self, content: str) -> str:
        """
        Infer email subject from content (for replies).

        Extracts first line or uses default.
        """
        lines = content.split('\n')
        first_line = lines[0].strip()
        if len(first_line) < 100:
            return first_line
        return "Your Support Request"


# Singleton instance
gmail_sender = GmailSender()
