"""
Agent Tools

Functions that the AI agent can call to interact with the system.
Each tool is defined with OpenAI function calling schema.
"""

from typing import Any, Dict, Optional
from uuid import UUID

from pydantic import BaseModel, Field
from sqlalchemy import or_, select, text
from sqlalchemy.orm import selectinload

from app.core.database import session_scope
from app.core.logging_config import get_logger
from app.crud import ticket
from app.intelligence.embeddings import embedding_service
from app.models import Conversation, Customer, KnowledgeBase

logger = get_logger(__name__)


# Tool Input/Output Schemas
class CreateTicketInput(BaseModel):
    """Input for create_ticket tool."""

    conversation_id: str = Field(..., description="Conversation UUID")
    customer_id: str = Field(..., description="Customer UUID")
    priority: str = Field(
        default="medium",
        description="Ticket priority: low, medium, high, critical",
    )
    reason: Optional[str] = Field(default=None, description="Reason for creating ticket")


class UpdateTicketInput(BaseModel):
    """Input for update_ticket tool."""

    ticket_id: str = Field(..., description="Ticket UUID")
    status: Optional[str] = Field(
        default=None,
        description="New status: open, in_progress, resolved, closed, escalated",
    )
    assigned_agent_id: Optional[str] = Field(
        default=None,
        description="Agent UUID to assign ticket to",
    )
    escalation_reason: Optional[str] = Field(
        default=None,
        description="Reason for escalation",
    )


class SearchKnowledgeBaseInput(BaseModel):
    """Input for search_knowledge_base tool."""

    query: str = Field(..., description="Search query")
    category: Optional[str] = Field(default=None, description="Filter by category")
    limit: int = Field(default=5, description="Max results to return")


class GetCustomerContextInput(BaseModel):
    """Input for get_customer_context tool."""

    customer_id: str = Field(..., description="Customer UUID")
    include_conversations: bool = Field(
        default=True,
        description="Include conversation history",
    )
    conversation_limit: int = Field(default=10, description="Max conversations")


async def _publish_event_safely(publish_coro: Any, event_name: str) -> None:
    """Publish a domain event without failing the already-committed DB action."""
    try:
        await publish_coro
    except Exception as e:
        logger.warning("Failed to publish event", event_name=event_name, error=str(e))


async def create_ticket(
    conversation_id: UUID,
    customer_id: UUID,
    priority: str = "medium",
    reason: Optional[str] = None,
) -> Dict[str, Any]:
    """
    Create a new support ticket from a conversation.

    This escalates the conversation and creates a tracked issue.
    """
    try:
        async with session_scope() as db:
            new_ticket = await ticket.create_from_conversation(
                db,
                conversation_id=conversation_id,
                customer_id=customer_id,
                priority=priority,
                metadata={"reason": reason} if reason else {},
            )

        from app.events import kafka_producer

        await _publish_event_safely(
            kafka_producer.publish_ticket_created(
                ticket_id=new_ticket.id,
                conversation_id=conversation_id,
                customer_id=customer_id,
                priority=priority,
                sla_deadline=new_ticket.sla_deadline,
            ),
            "ticket.created",
        )

        return {
            "success": True,
            "ticket_id": str(new_ticket.id),
            "status": new_ticket.status,
            "sla_deadline": (
                new_ticket.sla_deadline.isoformat() if new_ticket.sla_deadline else None
            ),
            "message": f"Ticket created with priority {priority}",
        }
    except Exception as e:
        logger.error("create_ticket failed", error=str(e), exc_info=True)
        return {"success": False, "error": str(e)}


async def update_ticket(
    ticket_id: UUID,
    status: Optional[str] = None,
    assigned_agent_id: Optional[UUID] = None,
    escalation_reason: Optional[str] = None,
) -> Dict[str, Any]:
    """
    Update an existing ticket.

    Can change status, assign agent, or add escalation reason.
    """
    try:
        async with session_scope() as db:
            if status == "resolved":
                updated = await ticket.resolve(db, ticket_id)
            elif status == "escalated":
                updated = await ticket.escalate(
                    db, ticket_id, escalation_reason or "Manual escalation"
                )
            elif status:
                current = await ticket.get(db, ticket_id)
                if not current:
                    return {"success": False, "error": "Ticket not found"}
                updated = await ticket.update(db, current, {"status": status})
            elif assigned_agent_id:
                updated = await ticket.assign_agent(db, ticket_id, assigned_agent_id)
            else:
                updated = await ticket.get(db, ticket_id)

            if not updated:
                return {"success": False, "error": "Ticket not found"}

        if status:
            from app.events import kafka_producer

            await _publish_event_safely(
                kafka_producer.publish_ticket_updated(
                    ticket_id=updated.id,
                    status=updated.status,
                    assigned_agent_id=updated.assigned_agent_id,
                    escalation_reason=updated.escalation_reason,
                ),
                "ticket.updated",
            )

        return {
            "success": True,
            "ticket_id": str(updated.id),
            "status": updated.status,
            "assigned_agent_id": (
                str(updated.assigned_agent_id) if updated.assigned_agent_id else None
            ),
            "message": "Ticket updated successfully",
        }
    except Exception as e:
        logger.error("update_ticket failed", error=str(e), exc_info=True)
        return {"success": False, "error": str(e)}


async def search_knowledge_base(
    query: str,
    category: Optional[str] = None,
    limit: int = 5,
) -> Dict[str, Any]:
    """
    Semantic search the knowledge base using vector similarity with fallback.

    Primary: pgvector cosine distance on embeddings.
    Fallback: ILIKE text search if vector search fails or returns weak results.
    """
    async with session_scope() as db:
        try:
            query_embedding = await embedding_service.generate_embedding(query)
            embedding_str = f"[{','.join(map(str, query_embedding))}]"

            stmt = text(
                """
                SELECT
                    id,
                    title,
                    content,
                    category,
                    tags,
                    source_url,
                    embedding <-> CAST(CAST(:embedding AS text) AS vector) AS distance
                FROM knowledge_base
                WHERE is_active = TRUE
                    AND embedding IS NOT NULL
                    AND (CAST(:category AS text) IS NULL OR category = CAST(:category AS text))
                ORDER BY embedding <-> CAST(CAST(:embedding AS text) AS vector)
                LIMIT :limit
                """
            )

            result = await db.execute(
                stmt,
                {
                    "embedding": embedding_str,
                    "category": category,
                    "limit": limit,
                },
            )
            rows = result.fetchall()

            results_list = []
            for row in rows:
                similarity = max(0.0, 1.0 - (row.distance / 2.0))
                results_list.append(
                    {
                        "id": str(row.id),
                        "title": row.title,
                        "content": row.content,
                        "category": row.category,
                        "tags": list(row.tags) if row.tags else [],
                        "source_url": row.source_url,
                        "similarity_score": round(similarity, 4),
                        "distance": round(row.distance, 4),
                        "method": "vector",
                    }
                )

            if results_list and any(r["similarity_score"] >= 0.5 for r in results_list):
                return {
                    "success": True,
                    "query": query,
                    "query_embedding_dimensions": len(query_embedding),
                    "results": results_list,
                    "count": len(results_list),
                    "method": "vector_similarity",
                }

            if results_list:
                logger.debug(
                    "Vector results below threshold, falling back to text search",
                    min_score=min(r["similarity_score"] for r in results_list),
                )
            await db.rollback()
            return await _fallback_text_search(db, query, category, limit)

        except Exception as e:
            logger.warning(
                "Vector search failed, falling back to text search",
                query=query,
                error=str(e),
            )
            await db.rollback()
            return await _fallback_text_search(db, query, category, limit)


async def _fallback_text_search(
    db: Any,
    query: str,
    category: Optional[str],
    limit: int,
) -> Dict[str, Any]:
    """Fallback keyword-based search using ILIKE on title and content."""
    try:
        stmt = select(KnowledgeBase).where(
            KnowledgeBase.is_active == True,  # noqa: E712
            or_(
                KnowledgeBase.title.ilike(f"%{query}%"),
                KnowledgeBase.content.ilike(f"%{query}%"),
            ),
        )
        if category:
            stmt = stmt.where(KnowledgeBase.category == category)
        stmt = stmt.limit(limit)

        result = await db.execute(stmt)
        articles = result.scalars().all()

        results_list = []
        for art in articles:
            results_list.append(
                {
                    "id": str(art.id),
                    "title": art.title,
                    "content": art.content,
                    "category": art.category,
                    "tags": list(art.tags) if art.tags else [],
                    "source_url": art.source_url,
                    "similarity_score": 0.5,
                    "distance": None,
                    "method": "text_search",
                }
            )

        return {
            "success": True,
            "query": query,
            "query_embedding_dimensions": None,
            "results": results_list,
            "count": len(results_list),
            "method": "fallback_text_search",
            "note": "Vector search unavailable or returned low-similarity results",
        }

    except Exception as e:
        logger.error(
            "Fallback text search also failed",
            query=query,
            error=str(e),
            exc_info=True,
        )
        return {
            "success": False,
            "error": f"Both vector and text search failed: {e}",
            "query": query,
            "results": [],
        }


async def get_customer_context(
    customer_id: UUID,
    include_conversations: bool = True,
    conversation_limit: int = 10,
) -> Dict[str, Any]:
    """
    Retrieve comprehensive customer context.

    Includes customer identifiers, conversation history, and open tickets.
    Relationships are eagerly loaded for async safety.
    """
    try:
        async with session_scope() as db:
            cust_result = await db.execute(
                select(Customer)
                .options(selectinload(Customer.identifiers))
                .where(Customer.id == customer_id)
            )
            cust = cust_result.scalar_one_or_none()
            if not cust:
                return {"success": False, "error": "Customer not found"}

            context: Dict[str, Any] = {
                "customer_id": str(cust.id),
                "created_at": cust.created_at.isoformat(),
                "metadata": cust.extra_data or {},
                "identifiers": [
                    {
                        "type": ident.identifier_type,
                        "value": ident.identifier_value,
                        "channel": ident.channel,
                        "is_primary": ident.is_primary,
                    }
                    for ident in cust.identifiers
                ],
            }

            if include_conversations:
                conv_result = await db.execute(
                    select(Conversation)
                    .options(
                        selectinload(Conversation.channel),
                        selectinload(Conversation.messages),
                    )
                    .where(Conversation.customer_id == customer_id)
                    .order_by(Conversation.created_at.desc())
                    .limit(conversation_limit)
                )
                convs = conv_result.scalars().all()
                context["conversations"] = [
                    {
                        "conversation_id": str(conv.id),
                        "subject": conv.subject,
                        "status": conv.status,
                        "channel": conv.channel.channel_name if conv.channel else None,
                        "created_at": conv.created_at.isoformat(),
                        "message_count": len(conv.messages) if conv.messages else 0,
                    }
                    for conv in convs
                ]

                open_tickets = await ticket.get_open_by_customer(db, customer_id)
                context["open_tickets"] = [
                    {
                        "ticket_id": str(t.id),
                        "priority": t.priority,
                        "status": t.status,
                        "created_at": t.created_at.isoformat(),
                        "sla_deadline": (
                            t.sla_deadline.isoformat() if t.sla_deadline else None
                        ),
                    }
                    for t in open_tickets
                ]

            return {"success": True, "context": context}
    except Exception as e:
        logger.error("get_customer_context failed", error=str(e), exc_info=True)
        return {"success": False, "error": str(e)}


# Tool registry for OpenAI function calling
TOOLS_DEFINITION = [
    {
        "type": "function",
        "function": {
            "name": "create_ticket",
            "description": (
                "Create a new support ticket from a conversation. Use when customer "
                "issue requires tracking, escalation, or follow-up."
            ),
            "parameters": CreateTicketInput.model_json_schema(),
        },
    },
    {
        "type": "function",
        "function": {
            "name": "update_ticket",
            "description": (
                "Update an existing ticket's status, assignment, or escalation. "
                "Use to change ticket state or assign to human agent."
            ),
            "parameters": UpdateTicketInput.model_json_schema(),
        },
    },
    {
        "type": "function",
        "function": {
            "name": "search_knowledge_base",
            "description": (
                "Search the knowledge base for articles that answer common questions. "
                "Use to find documentation, FAQs, or guides."
            ),
            "parameters": SearchKnowledgeBaseInput.model_json_schema(),
        },
    },
    {
        "type": "function",
        "function": {
            "name": "get_customer_context",
            "description": (
                "Retrieve customer information, conversation history, and open tickets. "
                "Use to understand customer's situation before responding."
            ),
            "parameters": GetCustomerContextInput.model_json_schema(),
        },
    },
]


# Tool dispatcher
TOOL_MAP = {
    "create_ticket": create_ticket,
    "update_ticket": update_ticket,
    "search_knowledge_base": search_knowledge_base,
    "get_customer_context": get_customer_context,
}


async def execute_tool(tool_name: str, arguments: Dict[str, Any]) -> Dict[str, Any]:
    """Execute a tool by name with validated, UUID-coerced arguments."""
    if tool_name not in TOOL_MAP:
        return {"success": False, "error": f"Unknown tool: {tool_name}"}

    tool_func = TOOL_MAP[tool_name]
    try:
        args = dict(arguments)
        for key in ("conversation_id", "customer_id", "ticket_id"):
            if args.get(key):
                args[key] = UUID(str(args[key]))
        if args.get("assigned_agent_id"):
            args["assigned_agent_id"] = UUID(str(args["assigned_agent_id"]))

        return await tool_func(**args)
    except Exception as e:
        return {"success": False, "error": str(e)}
