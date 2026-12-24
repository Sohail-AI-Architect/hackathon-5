"""
Web Channel Handler

Web support form integration.
Accepts JSON form submissions and optionally serves a self-contained HTML form.
"""

from __future__ import annotations

from typing import Optional

from fastapi import APIRouter, HTTPException, status
from fastapi.responses import HTMLResponse
from pydantic import BaseModel, EmailStr, Field

from app.channels.normalizer import normalizer
from app.core.logging_config import get_logger

logger = get_logger(__name__)
router = APIRouter()

SUPPORT_FORM_HTML = """
<!DOCTYPE html>
<html lang="en">
<head>
    <meta charset="utf-8">
    <meta name="viewport" content="width=device-width, initial-scale=1">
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
    <div id="status" aria-live="polite"></div>

    <script>
        function showStatus(lines, color) {
            const container = document.getElementById('status');
            container.replaceChildren();
            for (const line of lines) {
                const p = document.createElement('p');
                p.style.color = color;
                p.textContent = line;
                container.appendChild(p);
            }
        }

        document.getElementById('supportForm').addEventListener('submit', async (e) => {
            e.preventDefault();
            const formData = new FormData(e.target);
            const data = Object.fromEntries(formData.entries());
            showStatus(['Submitting...'], 'inherit');

            try {
                const response = await fetch('/api/v1/channels/support', {
                    method: 'POST',
                    headers: { 'Content-Type': 'application/json' },
                    body: JSON.stringify(data)
                });
                const result = await response.json();
                if (response.ok) {
                    showStatus([
                        `Success! Conversation ID: ${result.conversation_id}`,
                        result.message
                    ], 'green');
                    e.target.reset();
                } else {
                    const detail = typeof result.detail === 'string'
                        ? result.detail
                        : 'Request validation failed';
                    showStatus([`Error: ${detail}`], 'red');
                }
            } catch (error) {
                showStatus(['Network error: unable to reach the support service'], 'red');
            }
        });
    </script>
</body>
</html>
"""


class SupportFormRequest(BaseModel):
    """Web support form request model."""

    email: EmailStr = Field(..., description="Customer email address")
    name: str = Field(..., description="Customer full name")
    subject: str = Field(..., description="Message subject/topic")
    message: str = Field(..., description="Message content")
    priority: str = Field(default="medium", description="Priority: low, medium, high")
    category: Optional[str] = Field(default=None, description="Issue category")


class SupportFormResponse(BaseModel):
    """Web support form response model."""

    success: bool = True
    conversation_id: str = Field(..., description="Created conversation ID")
    message: str = Field(..., description="Human-readable status message")


@router.post("/support", response_model=SupportFormResponse, tags=["channels"])
async def submit_support_form(form_data: SupportFormRequest) -> SupportFormResponse:
    """
    Web support form endpoint.

    Receives a JSON form submission, persists customer/conversation/message
    through the normalizer, enqueues the inbound event, and returns the
    conversation ID. The assistant reply is delivered asynchronously through the
    worker and channel dispatcher.
    """
    try:
        sender_info = {
            "identifier_type": "email",
            "identifier_value": form_data.email,
            "name": form_data.name,
            "subject": form_data.subject,
        }

        inbound_msg, created = await normalizer.normalize_and_publish(
            channel="web",
            raw_payload=form_data.model_dump(),
            content=form_data.message,
            sender_info=sender_info,
            message_type="text",
        )

        logger.info(
            "Support form submitted",
            conversation_id=str(inbound_msg.conversation_id),
            created_new_customer=created,
        )

        return SupportFormResponse(
            success=True,
            conversation_id=str(inbound_msg.conversation_id),
            message="Your message has been received. Our AI assistant will respond shortly.",
        )

    except ValueError as e:
        logger.warning("Invalid support form submission", error=str(e))
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=str(e),
        )
    except HTTPException:
        raise
    except Exception as e:
        logger.error("Support form processing failed", error=str(e), exc_info=True)
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Failed to process support request",
        )


@router.get(
    "/support/form",
    response_class=HTMLResponse,
    tags=["channels"],
    summary="Serve a self-contained demo support form",
)
async def get_support_form_html() -> HTMLResponse:
    """Serve a minimal HTML form for manual testing (the production UI is external)."""
    return HTMLResponse(content=SUPPORT_FORM_HTML)
