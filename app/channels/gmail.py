"""
Gmail Channel Handler

Gmail API integration for inbound email processing.
Uses Gmail API to fetch new messages and publish to Kafka.
"""

from typing import List, Optional, Dict, Any
import asyncio
import base64
import logging
import re
from datetime import datetime
from google.oauth2.credentials import Credentials
from google_auth_oauthlib.flow import InstalledAppFlow
from google.auth.transport.requests import Request
from googleapiclient.discovery import build
from googleapiclient.errors import HttpError
import pickle
import os.path

from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel

from app.core.config import settings
from app.channels.models import GmailWebhookPayload, InboundMessage
from app.channels.normalizer import normalizer
from app.core.logging_config import get_logger

logger = get_logger(__name__)
router = APIRouter()

# Gmail API scopes
SCOPES = ['https://www.googleapis.com/auth/gmail.readonly']

# Path to store OAuth tokens
TOKEN_FILE = 'gmail_token.pickle'
CREDENTIALS_FILE = 'gmail_credentials.json'  # Downloaded from Google Cloud Console


class GmailService:
    """
    Gmail API service for fetching and processing emails.
    """

    def __init__(self):
        self.service = None
        self.creds = None

    def authenticate(self) -> bool:
        """
        Authenticate with Gmail API using OAuth2.

        Requires:
        - gmail_credentials.json in working directory (from Google Cloud Console)
        - First run will open browser for consent
        - Token is stored in gmail_token.pickle for subsequent runs

        Returns:
            True if authenticated successfully
        """
        if os.path.exists(TOKEN_FILE):
            with open(TOKEN_FILE, 'rb') as token:
                self.creds = pickle.load(token)

        # If there are no (valid) credentials, let the user log in
        if not self.creds or not self.creds.valid:
            if self.creds and self.creds.expired and self.creds.refresh_token:
                self.creds.refresh(Request())
            else:
                if not os.path.exists(CREDENTIALS_FILE):
                    logger.error(
                        "Gmail credentials file not found",
                        file=CREDENTIALS_FILE
                    )
                    return False

                flow = InstalledAppFlow.from_client_secrets_file(
                    CREDENTIALS_FILE, SCOPES)
                self.creds = flow.run_local_server(port=0)

            # Save credentials for next run
            with open(TOKEN_FILE, 'wb') as token:
                pickle.dump(self.creds, token)

        # Build Gmail service
        self.service = build('gmail', 'v1', credentials=self.creds)
        logger.info("Gmail authentication successful")
        return True

    async def fetch_unread_messages(
        self,
        max_results: int = 10,
        user_id: str = 'me'
    ) -> List[dict]:
        """
        Fetch unread messages from Gmail inbox.

        Args:
            max_results: Maximum number of messages to fetch
            user_id: Gmail user ID (usually 'me')

        Returns:
            List of message dictionaries with id, thread_id, snippet
        """
        if not self.service:
            if not self.authenticate():
                raise HTTPException(
                    status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                    detail="Gmail authentication failed"
                )

        try:
            # Search for unread messages in INBOX
            query = 'is:unread in:inbox'
            results = self.service.users().messages().list(
                userId=user_id,
                q=query,
                maxResults=max_results
            ).execute()

            messages = results.get('messages', [])
            logger.info("Fetched unread messages", count=len(messages))
            return messages

        except HttpError as error:
            logger.error("Gmail API error", error=str(error))
            raise HTTPException(
                status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                detail=f"Gmail API error: {error}"
            )

    async def get_message_details(
        self,
        message_id: str,
        user_id: str = 'me'
    ) -> dict:
        """
        Get full message details including headers and body.

        Args:
            message_id: Gmail message ID
            user_id: Gmail user ID

        Returns:
            Message dictionary with parsed content
        """
        try:
            message = self.service.users().messages().get(
                userId=user_id,
                id=message_id,
                format='full'
            ).execute()

            return self._parse_message(message)

        except HttpError as error:
            logger.error(
                "Failed to fetch message",
                message_id=message_id,
                error=str(error)
            )
            raise

    def _parse_message(self, message: dict) -> dict:
        """
        Parse Gmail message into structured format.

        Extracts:
        - From (email and name)
        - Subject
        - Date
        - Body (plain text preferred, HTML fallback)
        - Attachments
        """
        headers = message['payload']['headers']
        payload = message['payload']

        # Extract headers
        header_dict = {
            h['name'].lower(): h['value'] for h in headers
        }

        from_header = header_dict.get('from', '')
        subject = header_dict.get('subject', '')
        date = header_dict.get('date', '')

        # Extract email body
        body = self._extract_body(payload)

        # Check for attachments
        has_attachment = self._has_attachments(payload)

        return {
            'gmail_id': message['id'],
            'thread_id': message['threadId'],
            'from': from_header,
            'subject': subject,
            'date': date,
            'body': body,
            'snippet': message.get('snippet', ''),
            'has_attachment': has_attachment,
            'labels': message.get('labelIds', [])
        }

    def _extract_body(self, payload: dict) -> str:
        """
        Extract text body from message payload.

        Prefers plain text, falls back to HTML (stripped).
        """
        # If multipart, recursively find text/plain part
        if 'parts' in payload:
            for part in payload['parts']:
                if part.get('mimeType') == 'text/plain':
                    data = part['body'].get('data', '')
                    if data:
                        return self._decode_body(data)
                # Recurse into nested multipart
                if 'parts' in part:
                    body = self._extract_body(part)
                    if body:
                        return body

        # If not multipart, check mimeType
        mime_type = payload.get('mimeType', '')
        if mime_type == 'text/plain':
            data = payload['body'].get('data', '')
            if data:
                return self._decode_body(data)
        elif mime_type == 'text/html':
            data = payload['body'].get('data', '')
            if data:
                html = self._decode_body(data)
                # Simple HTML stripping (use html2text in production)
                return self._strip_html(html)

        return ""

    def _decode_body(self, data: str) -> str:
        """Decode base64url encoded body."""
        # Pad base64 string
        data += '=' * ((4 - len(data) % 4) % 4)
        decoded = base64.urlsafe_b64decode(data)
        return decoded.decode('utf-8', errors='ignore')

    def _strip_html(self, html: str) -> str:
        """Simple HTML tag stripping."""
        # Very basic - use BeautifulSoup in production
        import re
        clean = re.sub('<[^<]+?>', '', html)
        return clean.replace('&nbsp;', ' ').replace('&lt;', '<').replace('&gt;', '>')

    def _has_attachments(self, payload: dict) -> bool:
        """Check if message has attachments."""
        if 'parts' in payload:
            for part in payload['parts']:
                if part.get('filename', ''):
                    return True
                if 'parts' in part and self._has_attachments(part):
                    return True
        return False

    async def mark_as_read(
        self,
        message_id: str,
        user_id: str = 'me'
    ) -> bool:
        """
        Mark message as read (remove UNREAD label).

        Args:
            message_id: Gmail message ID
            user_id: Gmail user ID

        Returns:
            True if successful
        """
        try:
            self.service.users().messages().modify(
                userId=user_id,
                id=message_id,
                body={'removeLabelIds': ['UNREAD']}
            ).execute()
            logger.debug("Marked message as read", message_id=message_id)
            return True
        except HttpError as e:
            logger.error(
                "Failed to mark as read",
                message_id=message_id,
                error=str(e)
            )
            return False


# Singleton service
gmail_service = GmailService()


@router.post("/webhooks/gmail/fetch", tags=["channels"])
async def fetch_gmail_messages(
    limit: int = 10
) -> Dict[str, Any]:
    """
    Manual trigger endpoint to fetch unread Gmail messages.

    In production, this would be called by a scheduled job (K8s CronJob)
    or triggered by Gmail push notifications.

    Args:
        limit: Max number of messages to fetch

    Returns:
        Status with count of processed messages
    """
    try:
        messages = await gmail_service.fetch_unread_messages(max_results=limit)

        processed = 0
        errors = 0

        for msg_meta in messages:
            try:
                # Fetch full message
                msg_data = await gmail_service.get_message_details(msg_meta['id'])

                # Parse sender email
                from_header = msg_data['from']
                email = self._extract_email(from_header)

                sender_info = {
                    "identifier_type": "email",
                    "identifier_value": email,
                    "name": self._extract_name(from_header),
                    "subject": msg_data['subject']
                }

                # Normalize and publish
                inbound_msg, created = await normalizer.normalize_and_publish(
                    channel="gmail",
                    raw_payload=msg_data,
                    content=msg_data['body'][:10000],  # Limit length
                    sender_info=sender_info,
                    message_id=msg_data['gmail_id'],
                    message_type="text"
                )

                # Mark as read
                await gmail_service.mark_as_read(msg_data['gmail_id'])

                processed += 1
                logger.info(
                    "Processed Gmail message",
                    message_id=msg_data['gmail_id'],
                    conversation_id=inbound_msg.conversation_id
                )

            except Exception as e:
                errors += 1
                logger.error(
                    "Failed to process Gmail message",
                    message_id=msg_meta.get('id'),
                    error=str(e),
                    exc_info=True
                )

        return {
            "status": "completed",
            "fetched": len(messages),
            "processed": processed,
            "errors": errors
        }

    except Exception as e:
        logger.error("Gmail fetch failed", error=str(e), exc_info=True)
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=str(e)
        )


def _extract_email(from_header: str) -> str:
    """Extract email from 'Name <email@domain.com>' or 'email@domain.com'."""
    match = re.search(r'<([^>]+)>', from_header)
    if match:
        return match.group(1)
    return from_header.strip()


def _extract_name(from_header: str) -> Optional[str]:
    """Extract name from 'Name <email@domain.com>'."""
    match = re.match(r'^([^<]+)\s*<', from_header)
    if match:
        return match.group(1).strip()
    return None


# Background task runner (for polling approach)
async def run_gmail_poller(interval_seconds: int = 60):
    """
    Background task to poll Gmail periodically.

    Args:
        interval_seconds: How often to poll (default 60s)
    """
    logger.info("Starting Gmail poller", interval=interval_seconds)

    while True:
        try:
            await fetch_gmail_messages(limit=10)
        except Exception as e:
            logger.error("Gmail poller error", error=str(e))

        await asyncio.sleep(interval_seconds)
