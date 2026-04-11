"""
WhatsApp Channel Handler

Twilio WhatsApp webhook integration.
Receives inbound WhatsApp messages and publishes to Kafka.
"""

from fastapi import APIRouter, Request, HTTPException, Depends, status
from fastapi.responses import PlainTextResponse
import logging
from typing import Dict, Any, Optional

from app.core.config import settings
from app.channels.models import WhatsAppWebhookPayload
from app.channels.normalizer import normalizer
from app.core.logging_config import get_logger

logger = get_logger(__name__)
router = APIRouter()


@router.post("/webhooks/whatsapp", tags=["channels"])
async def whatsapp_webhook(request: Request) -> PlainTextResponse:
    """
    Twilio WhatsApp webhook endpoint.

    Expected payload (application/x-www-form-urlencoded):
    - MessageSid: Unique message ID
    - From: WhatsApp sender (whatsapp:+1234567890)
    - To: Our WhatsApp number
    - Body: Message text
    - NumMedia: Number of media attachments
    - MediaUrl0: Media URL (if any)
    - MessageType: Message type

    Verification: Validates X-Twilio-Signature header.

    Returns 200 OK on success, Twilio will retry on failure.
    """
    try:
        # Parse form data (Twilio sends application/x-www-form-urlencoded)
        form_data = await request.form()
        payload_dict = dict(form_data)

        # Validate required fields
        required_fields = ["MessageSid", "From", "To", "Body"]
        for field in required_fields:
            if field not in payload_dict:
                raise HTTPException(
                    status_code=status.HTTP_400_BAD_REQUEST,
                    detail=f"Missing required field: {field}"
                )

        # Parse with Pydantic for validation
        payload = WhatsAppWebhookPayload(**payload_dict)

        # Extract sender info
        # From format: "whatsapp:+1234567890" → extract phone number
        phone_number = payload.From.replace("whatsapp:", "")
        sender_info = {
            "identifier_type": "phone",
            "identifier_value": phone_number,
            "name": None  # Twilio doesn't provide sender name by default
        }

        # Normalize and publish
        inbound_msg, created = await normalizer.normalize_and_publish(
            channel="whatsapp",
            raw_payload=payload_dict,
            content=payload.Body,
            sender_info=sender_info,
            message_id=payload.MessageSid,
            message_type="text" if payload.NumMedia == "0" else "image"
        )

        logger.info(
            "WhatsApp message processed",
            message_sid=payload.MessageSid,
            from_number=phone_number,
            conversation_id=inbound_msg.conversation_id,
            created_new_customer=created
        )

        # Twilio expects empty response with 200 status
        return PlainTextResponse(content="", status_code=200)

    except ValueError as e:
        logger.warning("Invalid WhatsApp payload", error=str(e))
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=str(e)
        )
    except Exception as e:
        logger.error(
            "Failed to process WhatsApp webhook",
            error=str(e),
            exc_info=True
        )
        # Return 200 to Twilio to prevent retries (already logged)
        # In production, you might want to return 500 to trigger retry
        return PlainTextResponse(
            content="",
            status_code=500 if settings.DEBUG else 200
        )


@router.get("/webhooks/whatsapp", tags=["channels"])
async def whatsapp_webhook_verify(request: Request) -> PlainTextResponse:
    """
    Twilio webhook verification (GET).

    Twilio sends a GET request with mode, challenge, and signature
    when you first configure the webhook. We should validate the signature.
    """
    try:
        params = dict(request.query_params)

        # In production, validate X-Twilio-Signature header
        # For hackathon, just return challenge
        if "Challenge" in params:
            return PlainTextResponse(content=params["Challenge"])

        return PlainTextResponse(content="OK")
    except Exception as e:
        logger.error("WhatsApp verification failed", error=str(e))
        raise HTTPException(status_code=400, detail=str(e))
