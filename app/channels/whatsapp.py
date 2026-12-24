"""
WhatsApp Channel Handler

Twilio WhatsApp webhook integration.
Verifies X-Twilio-Signature, persists inbound messages, and publishes to Kafka.
"""

from fastapi import APIRouter, HTTPException, Request, status
from fastapi.responses import PlainTextResponse

from app.channels.models import WhatsAppWebhookPayload
from app.channels.normalizer import normalizer
from app.channels.security import verify_twilio_signature
from app.core.config import settings
from app.core.logging_config import get_logger

logger = get_logger(__name__)
router = APIRouter()


@router.post("/webhooks/whatsapp", tags=["channels"])
async def whatsapp_webhook(request: Request) -> PlainTextResponse:
    """
    Twilio WhatsApp webhook endpoint.

    Expected payload (application/x-www-form-urlencoded):
    MessageSid, From, To, Body, NumMedia, MediaUrl0, MessageType.

    Security:
    - Requires a configured TWILIO_AUTH_TOKEN (503 otherwise).
    - Rejects requests with a missing or invalid X-Twilio-Signature (403).

    Returns 200 OK on success; Twilio retries non-2xx responses.
    """
    try:
        form_data = await request.form()
        payload_dict = {str(key): str(value) for key, value in form_data.multi_items()}

        auth_token = settings.TWILIO_AUTH_TOKEN
        if not auth_token:
            logger.error("WhatsApp webhook rejected: TWILIO_AUTH_TOKEN is not configured")
            raise HTTPException(
                status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                detail="WhatsApp webhook is not configured",
            )

        signature = request.headers.get("X-Twilio-Signature")
        if not verify_twilio_signature(auth_token, str(request.url), payload_dict, signature):
            logger.warning("WhatsApp webhook rejected: invalid Twilio signature")
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Invalid Twilio signature",
            )

        required_fields = ["MessageSid", "From", "To", "Body"]
        for field in required_fields:
            if field not in payload_dict:
                raise HTTPException(
                    status_code=status.HTTP_400_BAD_REQUEST,
                    detail=f"Missing required field: {field}",
                )

        payload = WhatsAppWebhookPayload(**payload_dict)

        # Twilio sends "whatsapp:+1234567890"; store the E.164 number.
        phone_number = payload.From.replace("whatsapp:", "")
        sender_info = {
            "identifier_type": "phone",
            "identifier_value": phone_number,
            "name": None,
        }

        inbound_msg, created = await normalizer.normalize_and_publish(
            channel="whatsapp",
            raw_payload=payload_dict,
            content=payload.Body,
            sender_info=sender_info,
            message_id=payload.MessageSid,
            message_type="text" if payload.NumMedia == "0" else "image",
        )

        logger.info(
            "WhatsApp message processed",
            message_sid=payload.MessageSid,
            from_number=phone_number,
            conversation_id=inbound_msg.conversation_id,
            created_new_customer=created,
        )

        # Twilio expects an empty 200 response.
        return PlainTextResponse(content="", status_code=200)

    except HTTPException:
        raise
    except ValueError as e:
        logger.warning("Invalid WhatsApp payload", error=str(e))
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(e))
    except Exception as e:
        logger.error("Failed to process WhatsApp webhook", error=str(e), exc_info=True)
        # Non-2xx lets Twilio retry delivery.
        return PlainTextResponse(content="", status_code=status.HTTP_500_INTERNAL_SERVER_ERROR)


@router.get("/webhooks/whatsapp", tags=["channels"])
async def whatsapp_webhook_verify(request: Request) -> PlainTextResponse:
    """Echo the Twilio verification challenge when present."""
    params = dict(request.query_params)
    if "Challenge" in params:
        return PlainTextResponse(content=params["Challenge"])
    return PlainTextResponse(content="OK")
