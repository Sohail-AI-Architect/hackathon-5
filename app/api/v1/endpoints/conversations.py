"""
Conversation Endpoints

Read-only transcript retrieval for web clients polling after form submission.
"""

from datetime import datetime
from typing import Any, Dict, List, Optional
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query, status
from pydantic import BaseModel, Field
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import get_db
from app.crud import conversation as conversation_crud
from app.crud import message as message_crud

router = APIRouter()


class MessageItem(BaseModel):
    """Serialized message in a conversation transcript."""

    id: UUID
    conversation_id: UUID
    sender_type: str
    sender_id: Optional[UUID] = None
    message_type: str
    content: str
    channel_message_id: Optional[str] = None
    metadata: Dict[str, Any] = Field(default_factory=dict)
    created_at: datetime


class ConversationMessagesResponse(BaseModel):
    """Transcript response for a conversation."""

    conversation_id: UUID
    count: int
    messages: List[MessageItem]


@router.get(
    "/{conversation_id}/messages",
    response_model=ConversationMessagesResponse,
    tags=["conversations"],
)
async def get_conversation_messages(
    conversation_id: UUID,
    skip: int = Query(default=0, ge=0),
    limit: int = Query(default=100, ge=1, le=500),
    db: AsyncSession = Depends(get_db),
) -> ConversationMessagesResponse:
    """
    Return messages for a conversation in chronological order.

    Web clients use the conversation ID returned by POST /api/v1/channels/support
    to poll for the customer message and the agent reply.
    """
    conv = await conversation_crud.get(db, conversation_id)
    if not conv:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Conversation not found",
        )

    messages = await message_crud.get_by_conversation(
        db,
        conversation_id=conversation_id,
        skip=skip,
        limit=limit,
    )
    items = [
        MessageItem(
            id=msg.id,
            conversation_id=msg.conversation_id,
            sender_type=msg.sender_type,
            sender_id=msg.sender_id,
            message_type=msg.message_type,
            content=msg.content,
            channel_message_id=msg.channel_message_id,
            metadata=msg.extra_data or {},
            created_at=msg.created_at,
        )
        for msg in messages
    ]
    return ConversationMessagesResponse(
        conversation_id=conversation_id,
        count=len(items),
        messages=items,
    )
