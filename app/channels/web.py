"""
Web Channel Handler

Web support form integration.
Accepts form submissions from Next.js frontend and publishes to Kafka.
"""

from fastapi import APIRouter, Request, HTTPException, Depends, status
from fastapi.responses import JSONResponse
from pydantic import BaseModel, EmailStr, Field
from typing import Optional
import logging

from app.channels.models import WebFormPayload, InboundMessage
from app.channels.normalizer import normalizer
from app.core.logging_config import get_logger

logger = get_logger(__name__)
router = APIRouter()


class SupportFormRequest(BaseModel):
    """
    Web support form request model.
    """
    email: EmailStr = Field(..., description="Customer email address")
    name: str = Field(..., description="Customer full name")
    subject: str = Field(..., description="Message subject/topic")
    message: str = Field(..., description="Message content")
    priority: str = Field(default="medium", description="Priority: low, medium, high")
    category: Optional[str] = Field(default=None, description="Issue category")


class SupportFormResponse(BaseModel):
    """
    Web support form response model.
    """
    success: bool = True
    conversation_id: str = Field(..., description="Created conversation ID")
    message: str = Field(..., description="Human-readable status message")


@router.post("/support", response_model=SupportFormResponse, tags=["channels"])
async def submit_support_form(
    form_data: SupportFormRequest
) -> SupportFormResponse:
    """
    Web support form endpoint.

    Receives form submissions from Next.js frontend, normalizes the data,
    and publishes to Kafka for AI processing.

    Flow:
    1. Validate incoming form data (Pydantic)
    2. Normalize: get/create customer + conversation
    3. Publish inbound message to Kafka
    4. Return conversation ID to client (for polling/SSE)

    Client should poll or use WebSocket for response.
    Response will be available via messages.outbound topic.
    """
    try:
        # Build sender info
        sender_info = {
            "identifier_type": "email",
            "identifier_value": form_data.email,
            "name": form_data.name,
            "subject": form_data.subject
        }

        # Normalize and publish
        inbound_msg, created = await normalizer.normalize_and_publish(
            channel="web",
            raw_payload=form_data.dict(),
            content=form_data.message,
            sender_info=sender_info,
            message_type="text"
        )

        logger.info(
            "Support form submitted",
            email=form_data.email,
            name=form_data.name,
            conversation_id=inbound_msg.conversation_id,
            created_new_customer=created
        )

        return SupportFormResponse(
            success=True,
            conversation_id=str(inbound_msg.conversation_id),
            message="Your message has been received. Our AI assistant will respond shortly."
        )

    except ValueError as e:
        logger.warning(
            "Invalid support form submission",
            error=str(e),
            detail=form_data.dict() if 'form_data' in locals() else None
        )
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=str(e)
        )
    except Exception as e:
        logger.error(
            "Support form processing failed",
            error=str(e),
            exc_info=True
        )
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=f"Failed to process form: {str(e)}"
        )


@router.get("/support/form", tags=["channels"])
async def get_support_form_html() -> str:
    """
    Optional: Serve the HTML support form directly.

    In production, the Next.js frontend is separate.
    This endpoint is for quick testing/demo.
    """
    return """
    <!DOCTYPE html>
    <html>
    <head>
        <title>Support Request</title>
        <style>
            body { font-family: Arial, sans-serif; max-width: 600px; margin: 50px auto; padding: 20px; }
            input, textarea, select { width: 100%; padding: 10px; margin: 10px 0; border: 1px solid #ddd; border-radius: 4px; box-sizing: border-box; }
            button { background: #0070f3; color: white; padding: 12px 24px; border: none; border-radius: 4px; cursor: pointer; font-size: 16px; }
            button:hover { background: #0051a2; }
            label { font-weight: bold; }
        </style>
    </head>
    <body>
        <h1>Submit a Support Request</h1>
        <form id="supportForm">
            <label for="email">Email:</label>
            <input type="email" id="email" name="email" required>

            <label for="name">Name:</label>
            <input type="text" id="name" name="name" required>

            <label for="subject">Subject:</label>
            <input type="text" id="subject" name="subject" required>

            <label for="priority">Priority:</label>
            <select id="priority" name="priority">
                <option value="low">Low</option>
                <option value="medium" selected>Medium</option>
                <option value="high">High</option>
                <option value="critical">Critical</option>
            </select>

            <label for="message">Message:</label>
            <textarea id="message" name="message" rows="6" required></textarea>

            <button type="submit">Submit</button>
        </form>
        <div id="status"></div>

        <script>
            document.getElementById('supportForm').addEventListener('submit', async (e) => {
                e.preventDefault();
                const formData = new FormData(e.target);
                const data = Object.fromEntries(formData.entries());

                document.getElementById('status').innerHTML = 'Submitting...';

                try {
                    const response = await fetch('/api/v1/channels/web/support', {
                        method: 'POST',
                        headers: { 'Content-Type': 'application/json' },
                        body: JSON.stringify(data)
                    });

                    const result = await response.json();

                    if (response.ok) {
                        document.getElementById('status').innerHTML = `
                            <p style="color: green;">Success! Conversation ID: ${result.conversation_id}</p>
                            <p>${result.message}</p>
                        `;
                        e.target.reset();
                    } else {
                        document.getElementById('status').innerHTML = `
                            <p style="color: red;">Error: ${result.detail || 'Unknown error'}</p>
                        `;
                    }
                } catch (error) {
                    document.getElementById('status').innerHTML = `<p style="color: red;">Network error: ${error}</p>`;
                }
            });
        </script>
    </body>
    </html>
    """
