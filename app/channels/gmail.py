"""
Gmail Channel Handler

Gmail API integration for inbound email processing.
Uses Gmail API to fetch new messages and publish them to Kafka.
OAuth tokens are stored as JSON (never pickle) in a gitignored file.
"""

from __future__ import annotations

import asyncio
import base64
import html
import os
import re
from typing import Any, Dict, List, Optional

from fastapi import APIRouter, HTTPException, status
from google.auth.transport.requests import Request
from google.oauth2.credentials import Credentials
from google_auth_oauthlib.flow import InstalledAppFlow
from googleapiclient.discovery import build
from googleapiclient.errors import HttpError

from app.channels.normalizer import normalizer
from app.core.config import settings
from app.core.logging_config import get_logger

logger = get_logger(__name__)
router = APIRouter()

# Gmail API scopes required for polling, marking read, and sending.
SCOPES = [
    "https://www.googleapis.com/auth/gmail.modify",
    "https://www.googleapis.com/auth/gmail.send",
]


def load_gmail_credentials(
    token_file: Optional[str] = None,
    scopes: Optional[List[str]] = None,
) -> Optional[Credentials]:
    """Load OAuth credentials from a JSON token file and refresh if needed."""
    token_path = token_file or settings.GMAIL_TOKEN_FILE
    if not os.path.exists(token_path):
        return None

    try:
        creds = Credentials.from_authorized_user_file(token_path, scopes or SCOPES)
        if not creds.valid:
            if creds.expired and creds.refresh_token:
                creds.refresh(Request())
            else:
                return None
        with open(token_path, "w", encoding="utf-8") as token:
            token.write(creds.to_json())
        return creds
    except Exception as e:
        logger.error("Failed to load Gmail credentials", token_file=token_path, error=str(e))
        return None


class GmailService:
    """Gmail API service for fetching and processing emails."""

    def __init__(self) -> None:
        self.service: Any = None
        self.creds: Optional[Credentials] = None

    def authenticate(self) -> bool:
        """
        Authenticate with Gmail API using OAuth2.

        Loads gmail_token.json when available. If no valid token exists, runs
        the installed-app OAuth flow using GMAIL_CREDENTIALS_FILE and writes a
        new token file. Blocking calls should be invoked via asyncio.to_thread.
        """
        self.creds = load_gmail_credentials()
        if not self.creds:
            if not os.path.exists(settings.GMAIL_CREDENTIALS_FILE):
                logger.error("Gmail credentials file not found", file=settings.GMAIL_CREDENTIALS_FILE)
                return False
            try:
                flow = InstalledAppFlow.from_client_secrets_file(
                    settings.GMAIL_CREDENTIALS_FILE, SCOPES
                )
                self.creds = flow.run_local_server(port=0)
                with open(settings.GMAIL_TOKEN_FILE, "w", encoding="utf-8") as token:
                    token.write(self.creds.to_json())
            except Exception as e:
                logger.error("Gmail OAuth flow failed", error=str(e))
                return False

        self.service = build("gmail", "v1", credentials=self.creds)
        logger.info("Gmail authentication successful")
        return True

    async def _ensure_authenticated(self) -> None:
        if self.service is not None:
            return
        authenticated = await asyncio.to_thread(self.authenticate)
        if not authenticated:
            raise HTTPException(
                status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                detail="Gmail authentication failed",
            )

    async def fetch_unread_messages(
        self,
        max_results: int = 10,
        user_id: str = "me",
    ) -> List[dict]:
        """Fetch unread inbox message metadata (id, threadId)."""
        await self._ensure_authenticated()

        try:
            query = "is:unread in:inbox"
            results = await asyncio.to_thread(
                lambda: self.service.users()
                .messages()
                .list(userId=user_id, q=query, maxResults=max_results)
                .execute()
            )
            messages = results.get("messages", [])
            logger.info("Fetched unread messages", count=len(messages))
            return messages
        except HttpError as error:
            logger.error("Gmail API error", error=str(error))
            raise HTTPException(
                status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                detail="Gmail API unavailable",
            ) from error

    async def get_message_details(
        self,
        message_id: str,
        user_id: str = "me",
    ) -> dict:
        """Get full message details including headers and parsed body."""
        await self._ensure_authenticated()
        try:
            message = await asyncio.to_thread(
                lambda: self.service.users()
                .messages()
                .get(userId=user_id, id=message_id, format="full")
                .execute()
            )
            return self._parse_message(message)
        except HttpError as error:
            logger.error("Failed to fetch message", message_id=message_id, error=str(error))
            raise HTTPException(
                status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                detail="Gmail API unavailable",
            ) from error

    def _parse_message(self, message: dict) -> dict:
        """Parse a Gmail message into a structured dictionary."""
        headers = message["payload"]["headers"]
        payload = message["payload"]

        header_dict = {h["name"].lower(): h["value"] for h in headers}
        from_header = header_dict.get("from", "")
        subject = header_dict.get("subject", "")
        date = header_dict.get("date", "")

        return {
            "gmail_id": message["id"],
            "thread_id": message["threadId"],
            "from": from_header,
            "subject": subject,
            "date": date,
            "body": self._extract_body(payload),
            "snippet": message.get("snippet", ""),
            "has_attachment": self._has_attachments(payload),
            "labels": message.get("labelIds", []),
        }

    def _extract_body(self, payload: dict) -> str:
        """Extract text body from message payload (plain text preferred, HTML fallback)."""
        if "parts" in payload:
            for part in payload["parts"]:
                if part.get("mimeType") == "text/plain":
                    data = part.get("body", {}).get("data", "")
                    if data:
                        return self._decode_body(data)
                if "parts" in part:
                    body = self._extract_body(part)
                    if body:
                        return body

        mime_type = payload.get("mimeType", "")
        data = payload.get("body", {}).get("data", "")
        if mime_type == "text/plain" and data:
            return self._decode_body(data)
        if mime_type == "text/html" and data:
            return self._strip_html(self._decode_body(data))
        return ""

    def _decode_body(self, data: str) -> str:
        """Decode base64url encoded body."""
        data += "=" * ((4 - len(data) % 4) % 4)
        decoded = base64.urlsafe_b64decode(data)
        return decoded.decode("utf-8", errors="ignore")

    def _strip_html(self, html_text: str) -> str:
        """Strip simple HTML tags and decode common entities."""
        clean = re.sub(r"<[^<]+?>", "", html_text)
        return html.unescape(clean).replace("\xa0", " ")

    def _has_attachments(self, payload: dict) -> bool:
        """Check if a message payload contains attachments."""
        if "parts" in payload:
            for part in payload["parts"]:
                if part.get("filename", ""):
                    return True
                if "parts" in part and self._has_attachments(part):
                    return True
        return False

    async def mark_as_read(self, message_id: str, user_id: str = "me") -> bool:
        """Remove the UNREAD label from a message."""
        if self.service is None:
            await self._ensure_authenticated()
        try:
            await asyncio.to_thread(
                lambda: self.service.users()
                .messages()
                .modify(userId=user_id, id=message_id, body={"removeLabelIds": ["UNREAD"]})
                .execute()
            )
            logger.debug("Marked message as read", message_id=message_id)
            return True
        except HttpError as e:
            logger.error("Failed to mark as read", message_id=message_id, error=str(e))
            return False


# Singleton service
gmail_service = GmailService()


@router.post("/webhooks/gmail/fetch", tags=["channels"])
async def fetch_gmail_messages(limit: int = 10) -> Dict[str, Any]:
    """
    Manual/scheduled trigger to fetch unread Gmail messages.

    In production this can be called by a scheduled job (Kubernetes CronJob) or
    triggered by Gmail push notifications.
    """
    try:
        messages = await gmail_service.fetch_unread_messages(max_results=limit)
        processed = 0
        errors = 0

        for msg_meta in messages:
            try:
                msg_data = await gmail_service.get_message_details(msg_meta["id"])
                from_header = msg_data["from"]
                email = _extract_email(from_header)

                sender_info = {
                    "identifier_type": "email",
                    "identifier_value": email,
                    "name": _extract_name(from_header),
                    "subject": msg_data["subject"],
                }

                inbound_msg, _created = await normalizer.normalize_and_publish(
                    channel="gmail",
                    raw_payload=msg_data,
                    content=msg_data["body"][:10000],
                    sender_info=sender_info,
                    message_id=msg_data["gmail_id"],
                    message_type="text",
                )

                await gmail_service.mark_as_read(msg_data["gmail_id"])
                processed += 1
                logger.info(
                    "Processed Gmail message",
                    message_id=msg_data["gmail_id"],
                    conversation_id=inbound_msg.conversation_id,
                )
            except Exception as e:
                errors += 1
                logger.error(
                    "Failed to process Gmail message",
                    message_id=msg_meta.get("id"),
                    error=str(e),
                    exc_info=True,
                )

        return {
            "status": "completed",
            "fetched": len(messages),
            "processed": processed,
            "errors": errors,
        }
    except HTTPException:
        raise
    except Exception as e:
        logger.error("Gmail fetch failed", error=str(e), exc_info=True)
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Gmail fetch failed",
        ) from e


def _extract_email(from_header: str) -> str:
    """Extract email from 'Name <email@domain.com>' or 'email@domain.com'."""
    match = re.search(r"<([^>]+)>", from_header)
    if match:
        return match.group(1).strip()
    return from_header.strip()


def _extract_name(from_header: str) -> Optional[str]:
    """Extract display name from 'Name <email@domain.com>'."""
    match = re.match(r"^([^<]+)\s*<", from_header)
    if match:
        return match.group(1).strip().strip('"')
    return None


async def run_gmail_poller(interval_seconds: int = 60) -> None:
    """Background task that polls Gmail periodically."""
    logger.info("Starting Gmail poller", interval=interval_seconds)
    while True:
        try:
            await fetch_gmail_messages(limit=10)
        except Exception as e:
            logger.error("Gmail poller error", error=str(e))
        await asyncio.sleep(interval_seconds)
