"""
Channel Message Models

Common message format for all channels.
These models normalize inbound/outbound messages across channels.
"""

from typing import Any, Dict, Optional
from uuid import UUID

from pydantic import BaseModel, Field


class InboundMessage(BaseModel):
    """
    Normalized inbound message from any channel.

    This is the canonical format published to messages.inbound topic.
    """
    message_id: UUID = Field(..., description="Unique message identifier")
    conversation_id: UUID = Field(..., description="Conversation UUID")
    customer_id: UUID = Field(..., description="Customer UUID")
    channel: str = Field(..., description="Source channel: web, gmail, whatsapp")
    content: str = Field(..., description="Message text content")
    message_type: str = Field(default="text", description="Message type: text, image, file, audio, video")
    sender_type: str = Field(default="customer", description="Sender: customer, agent, system")
    channel_message_id: Optional[str] = Field(default=None, description="Original message ID from channel")
    raw_payload: Dict[str, Any] = Field(default_factory=dict, description="Full original payload from channel")
    metadata: Dict[str, Any] = Field(default_factory=dict, description="Additional metadata")
    timestamp: Optional[str] = Field(default=None, description="Original message timestamp")


class OutboundMessage(BaseModel):
    """
    Normalized outbound message to any channel.

    This is the format consumed from messages.outbound topic.
    """
    conversation_id: UUID = Field(..., description="Conversation UUID")
    customer_id: UUID = Field(..., description="Customer UUID")
    channel: str = Field(..., description="Target channel: web, gmail, whatsapp")
    content: str = Field(..., description="Message text content")
    message_type: str = Field(default="text", description="Message type")
    sender_type: str = Field(default="agent", description="Sender: customer, agent, system")
    original_message_id: Optional[UUID] = Field(default=None, description="Original inbound message ID")
    metadata: Dict[str, Any] = Field(default_factory=dict, description="Additional metadata")


class WhatsAppWebhookPayload(BaseModel):
    """
    Twilio WhatsApp webhook payload (simplified).
    """
    MessageSid: str = Field(..., description="Twilio message SID")
    From: str = Field(..., description="WhatsApp number with prefix (whatsapp:+1234567890)")
    To: str = Field(..., description="Our WhatsApp number")
    Body: str = Field(..., description="Message text")
    NumMedia: str = Field(default="0", description="Number of media attachments")
    MediaUrl0: Optional[str] = Field(default=None, description="First media URL if present")
    MessageType: str = Field(default="text", description="Message type from Twilio")
    Timestamp: Optional[str] = Field(default=None, description="Message timestamp")


class GmailWebhookPayload(BaseModel):
    """
    Gmail push notification payload (simplified).
    """
    email_address: str = Field(..., description="Gmail address that received message")
    message_id: str = Field(..., description="Gmail message ID")
    thread_id: str = Field(..., description="Gmail thread ID")
    snippet: Optional[str] = Field(default=None, description="Message preview")
    sender: str = Field(..., description="Sender email and name")
    subject: Optional[str] = Field(default=None, description="Email subject")
    has_attachment: bool = Field(default=False, description="Has attachments")


class WebFormPayload(BaseModel):
    """
    Web support form payload.
    """
    email: str = Field(..., description="Customer email")
    name: str = Field(..., description="Customer name")
    subject: str = Field(..., description="Message subject/topic")
    message: str = Field(..., description="Message content")
    priority: Optional[str] = Field(default="medium", description="Priority: low, medium, high")
    category: Optional[str] = Field(default=None, description="Issue category")
