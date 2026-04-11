"""
Agent Tools

Functions that the AI agent can call to interact with the system.
Each tool is defined with OpenAI function calling schema.
"""

from typing import Dict, List, Optional, Any
from uuid import UUID
from datetime import datetime, timedelta
from pydantic import BaseModel, Field
import json

from app.crud import customer, conversation, message, ticket
from app.core.database import get_db
from app.models import KnowledgeBase
from app.intelligence.embeddings import embedding_service
from sqlalchemy import select
import logging

logger = logging.getLogger(__name__)


# Tool Input/Output Schemas
class CreateTicketInput(BaseModel):
    """Input for create_ticket tool."""
    conversation_id: str = Field(..., description="Conversation UUID")
    customer_id: str = Field(..., description="Customer UUID")
    priority: str = Field(
        default="medium",
        description="Ticket priority: low, medium, high, critical"
    )
    reason: Optional[str] = Field(
        default=None,
        description="Reason for creating ticket"
    )


class UpdateTicketInput(BaseModel):
    """Input for update_ticket tool."""
    ticket_id: str = Field(..., description="Ticket UUID")
    status: Optional[str] = Field(
        default=None,
        description="New status: open, in_progress, resolved, closed, escalated"
    )
    assigned_agent_id: Optional[str] = Field(
        default=None,
        description="Agent UUID to assign ticket to"
    )
    escalation_reason: Optional[str] = Field(
        default=None,
        description="Reason for escalation"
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
        description="Include conversation history"
    )
    conversation_limit: int = Field(default=10, description="Max conversations")


# Tool implementations
async def create_ticket(
    conversation_id: UUID,
    customer_id: UUID,
    priority: str = "medium",
    reason: Optional[str] = None
) -> Dict[str, Any]:
    """
    Create a new support ticket from a conversation.

    This escalates the conversation and creates a tracked issue.
    """
    async for db in get_db():
        try:
            # Create ticket
            new_ticket = await ticket.create_from_conversation(
                db,
                conversation_id=conversation_id,
                customer_id=customer_id,
                priority=priority,
                metadata={"reason": reason} if reason else {}
            )

            # Publish event
            from app.events import kafka_producer
            await kafka_producer.publish_ticket_created(
                ticket_id=new_ticket.id,
                conversation_id=conversation_id,
                customer_id=customer_id,
                priority=priority,
                sla_deadline=new_ticket.sla_deadline
            )

            await db.commit()

            return {
                "success": True,
                "ticket_id": str(new_ticket.id),
                "status": new_ticket.status,
                "sla_deadline": new_ticket.sla_deadline.isoformat() if new_ticket.sla_deadline else None,
                "message": f"Ticket created with priority {priority}"
            }
        except Exception as e:
            await db.rollback()
            return {
                "success": False,
                "error": str(e)
            }


async def update_ticket(
    ticket_id: UUID,
    status: Optional[str] = None,
    assigned_agent_id: Optional[UUID] = None,
    escalation_reason: Optional[str] = None
) -> Dict[str, Any]:
    """
    Update an existing ticket.

    Can change status, assign agent, or add escalation reason.
    """
    async for db in get_db():
        try:
            # Handle status updates
            if status == "resolved":
                updated = await ticket.resolve(db, ticket_id)
            elif status == "escalated":
                updated = await ticket.escalate(db, ticket_id, escalation_reason or "Manual escalation")
            elif status:
                # Generic status update
                updated = await ticket.update(db, await ticket.get(db, ticket_id), {"status": status})
            elif assigned_agent_id:
                updated = await ticket.assign_agent(db, ticket_id, assigned_agent_id)
            else:
                updated = await ticket.get(db, ticket_id)

            if not updated:
                return {"success": False, "error": "Ticket not found"}

            # Publish event if status changed
            if status:
                from app.events import kafka_producer
                await kafka_producer.publish_ticket_updated(
                    ticket_id=ticket_id,
                    status=updated.status,
                    assigned_agent_id=updated.assigned_agent_id,
                    escalation_reason=updated.escalation_reason
                )

            await db.commit()

            return {
                "success": True,
                "ticket_id": str(updated.id),
                "status": updated.status,
                "assigned_agent_id": str(updated.assigned_agent_id) if updated.assigned_agent_id else None,
                "message": "Ticket updated successfully"
            }
        except Exception as e:
            await db.rollback()
            return {"success": False, "error": str(e)}


async def search_knowledge_base(
    query: str,
    category: Optional[str] = None,
    limit: int = 5
) -> Dict[str, Any]:
    """
    Semantic search the knowledge base using vector similarity with fallback.

    Primary: pgvector cosine similarity on embeddings.
    Fallback: ILIKE text search on title+content if vector search fails or returns insufficient results.
    Returns ranked results with similarity scores.
    """
    from sqlalchemy import text, or_
    from app.intelligence.embeddings import embedding_service
    from app.core.database import get_db

    async for db in get_db():
        try:
            # Try vector search first
            query_embedding = await embedding_service.generate_embedding(query)
            embedding_str = f"[{','.join(map(str, query_embedding))}]"

            stmt = text(f"""
                SELECT
                    id,
                    title,
                    content,
                    category,
                    tags,
                    source_url,
                    embedding <-> :embedding as distance
                FROM knowledge_base
                WHERE is_active = TRUE
                    AND embedding IS NOT NULL
                    {f"AND category = :category" if category else ""}
                ORDER BY embedding <-> :embedding
                LIMIT :limit
            """)

            params = {
                "embedding": embedding_str,
                "limit": limit
            }
            if category:
                params["category"] = category

            result = await db.execute(stmt, params)
            rows = result.fetchall()

            # If we got enough results with good similarity, return them
            results_list = []
            if rows:
                for row in rows:
                    similarity = max(0.0, 1.0 - (row.distance / 2.0))
                    results_list.append({
                        "id": str(row.id),
                        "title": row.title,
                        "content": row.content,
                        "category": row.category,
                        "tags": list(row.tags) if row.tags else [],
                        "source_url": row.source_url,
                        "similarity_score": round(similarity, 4),
                        "distance": round(row.distance, 4),
                        "method": "vector"
                    })

                # Return if we have results with at least minimal similarity (>0.5)
                if any(r["similarity_score"] >= 0.5 for r in results_list):
                    return {
                        "success": True,
                        "query": query,
                        "query_embedding_dimensions": len(query_embedding),
                        "results": results_list,
                        "count": len(results_list),
                        "method": "vector_similarity"
                    }
                else:
                    logger.debug("Vector results below threshold, falling back to text search",
                               min_score=min(r["similarity_score"] for r in results_list))
            # If no results or all below threshold, fall back to keyword search
            return await _fallback_text_search(db, query, category, limit)

        except Exception as e:
            logger.warning(
                "Vector search failed, falling back to text search",
                query=query,
                error=str(e)
            )
            # Fallback on any error
            return await _fallback_text_search(db, query, category, limit)


async def _fallback_text_search(
    db,
    query: str,
    category: Optional[str],
    limit: int
) -> Dict[str, Any]:
    """
    Fallback keyword-based search using PostgreSQL full-text search capabilities.

    Searches title and content using ILIKE for simple pattern matching.
    More sophisticated: could use tsvector and GIN indexes.
    """
    from app.models import KnowledgeBase
    from sqlalchemy import or_

    try:
        # Build query with ILIKE matching on title and content
        stmt = select(KnowledgeBase).where(
            KnowledgeBase.is_active == True,
            or_(
                KnowledgeBase.title.ilike(f"%{query}%"),
                KnowledgeBase.content.ilike(f"%{query}%")
            )
        )

        if category:
            stmt = stmt.where(KnowledgeBase.category == category)

        stmt = stmt.limit(limit)

        result = await db.execute(stmt)
        articles = result.scalars().all()

        results_list = []
        for art in articles:
            # Simple relevance score based on position/keyword occurrence
            # In production, use ts_rank or similar
            results_list.append({
                "id": str(art.id),
                "title": art.title,
                "content": art.content,
                "category": art.category,
                "tags": list(art.tags) if art.tags else [],
                "source_url": art.source_url,
                "similarity_score": 0.5,  # Placeholder - could calculate actual relevance
                "distance": None,
                "method": "text_search"
            })

        return {
            "success": True,
            "query": query,
            "query_embedding_dimensions": None,
            "results": results_list,
            "count": len(results_list),
            "method": "fallback_text_search",
            "note": "Vector search unavailable or returned low-similarity results"
        }

    except Exception as e:
        logger.error(
            "Fallback text search also failed",
            query=query,
            error=str(e),
            exc_info=True
        )
        return {
            "success": False,
            "error": f"Both vector and text search failed: {str(e)}",
            "query": query,
            "results": []
        }


async def get_customer_context(
    customer_id: UUID,
    include_conversations: bool = True,
    conversation_limit: int = 10
) -> Dict[str, Any]:
    """
    Retrieve comprehensive customer context.

    Includes customer info, identifiers, conversation history, and open tickets.
    """
    async for db in get_db():
        try:
            # Get customer with relationships
            cust = await customer.get(db, customer_id)
            if not cust:
                return {"success": False, "error": "Customer not found"}

            context = {
                "customer_id": str(cust.id),
                "created_at": cust.created_at.isoformat(),
                "metadata": cust.extra_data or {},
                "identifiers": []
            }

            # Add identifiers
            for ident in cust.identifiers:
                context["identifiers"].append({
                    "type": ident.identifier_type,
                    "value": ident.identifier_value,
                    "channel": ident.channel,
                    "is_primary": ident.is_primary
                })

            # Add conversation history
            if include_conversations:
                convs = await conversation.get_by_customer(
                    db,
                    customer_id,
                    limit=conversation_limit
                )
                context["conversations"] = []
                for conv in convs:
                    conv_data = {
                        "conversation_id": str(conv.id),
                        "subject": conv.subject,
                        "status": conv.status,
                        "channel": conv.channel.channel_name if conv.channel else None,
                        "created_at": conv.created_at.isoformat(),
                        "message_count": len(conv.messages) if conv.messages else 0
                    }
                    context["conversations"].append(conv_data)

                # Get open tickets
                open_tickets = await ticket.get_open_by_customer(db, customer_id)
                context["open_tickets"] = [
                    {
                        "ticket_id": str(t.id),
                        "priority": t.priority,
                        "status": t.status,
                        "created_at": t.created_at.isoformat(),
                        "sla_deadline": t.sla_deadline.isoformat() if t.sla_deadline else None
                    }
                    for t in open_tickets
                ]

            return {
                "success": True,
                "context": context
            }
        except Exception as e:
            return {"success": False, "error": str(e)}


# Tool registry for OpenAI function calling
TOOLS_DEFINITION = [
    {
        "type": "function",
        "function": {
            "name": "create_ticket",
            "description": "Create a new support ticket from a conversation. Use when customer issue requires tracking, escalation, or follow-up.",
            "parameters": CreateTicketInput.model_json_schema()
        }
    },
    {
        "type": "function",
        "function": {
            "name": "update_ticket",
            "description": "Update an existing ticket's status, assignment, or escalation. Use to change ticket state or assign to human agent.",
            "parameters": UpdateTicketInput.model_json_schema()
        }
    },
    {
        "type": "function",
        "function": {
            "name": "search_knowledge_base",
            "description": "Search the knowledge base for articles that answer common questions. Use to find documentation, FAQs, or guides.",
            "parameters": SearchKnowledgeBaseInput.model_json_schema()
        }
    },
    {
        "type": "function",
        "function": {
            "name": "get_customer_context",
            "description": "Retrieve customer information, conversation history, and open tickets. Use to understand customer's situation before responding.",
            "parameters": GetCustomerContextInput.model_json_schema()
        }
    }
]


# Tool dispatcher
TOOL_MAP = {
    "create_ticket": create_ticket,
    "update_ticket": update_ticket,
    "search_knowledge_base": search_knowledge_base,
    "get_customer_context": get_customer_context,
}


async def execute_tool(tool_name: str, arguments: Dict[str, Any]) -> Dict[str, Any]:
    """
    Execute a tool by name with given arguments.

    Args:
        tool_name: Name of the tool to execute
        arguments: Tool arguments as dictionary

    Returns:
        Tool execution result
    """
    if tool_name not in TOOL_MAP:
        return {"success": False, "error": f"Unknown tool: {tool_name}"}

    tool_func = TOOL_MAP[tool_name]
    try:
        # Convert string IDs to UUIDs where needed
        if "conversation_id" in arguments:
            arguments["conversation_id"] = UUID(arguments["conversation_id"])
        if "customer_id" in arguments:
            arguments["customer_id"] = UUID(arguments["customer_id"])
        if "ticket_id" in arguments:
            arguments["ticket_id"] = UUID(arguments["ticket_id"])
        if "assigned_agent_id" in arguments and arguments["assigned_agent_id"]:
            arguments["assigned_agent_id"] = UUID(arguments["assigned_agent_id"])

        result = await tool_func(**arguments)
        return result
    except Exception as e:
        return {"success": False, "error": str(e)}
