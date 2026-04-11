"""
AI Agent Core

OpenAI-powered agent with function calling capabilities.
Processes inbound messages and generates responses.
"""

from typing import Dict, List, Optional, Any
from uuid import UUID
from datetime import datetime
import json
import logging
from openai import AsyncOpenAI
from openai.types.chat import ChatCompletionMessageParam, ChatCompletionToolParam

from app.core.config import settings
from app.core.database import get_db
from app.models import Message
from app.crud import conversation as conversation_crud
from app.crud import message as message_crud
from app.crud import customer as customer_crud
from app.crud import agent_metric as agent_metric_crud
from app.events import kafka_producer
from .tools import TOOLS_DEFINITION, execute_tool

logger = logging.getLogger(__name__)


class Agent:
    """
    AI Agent that processes customer messages and takes actions.

    The agent:
    1. Receives a message context
    2. Fetches conversation history and customer data
    3. Uses OpenAI with function calling to decide response/actions
    4. Executes selected tools
    5. Generates final response
    6. Publishes metrics and response events

    System Prompt defines agent behavior, tone, and constraints.
    """

    def __init__(self):
        # Build OpenRouter headers
        headers = {}
        if settings.OPENROUTER_HTTP_REFERER:
            headers["HTTP-Referer"] = settings.OPENROUTER_HTTP_REFERER
        if settings.OPENROUTER_X_TITLE:
            headers["X-Title"] = settings.OPENROUTER_X_TITLE

        self.client = AsyncOpenAI(
            api_key=settings.OPENROUTER_API_KEY,
            base_url=settings.OPENROUTER_BASE_URL,
            default_headers=headers if headers else None
        )
        self.model = settings.LLM_MODEL
        self.max_iterations = 5  # Prevent infinite tool call loops

        # System prompt defining agent behavior
        self.system_prompt = """You are a helpful Customer Success Assistant for a SaaS company.

Your responsibilities:
- Answer customer questions accurately using the knowledge base
- Provide step-by-step solutions for technical issues
- Escalate complex issues to human agents when needed
- Create tickets for issues that require tracking or follow-up
- Maintain a professional, friendly tone

Guidelines:
- Be concise but thorough
- Use knowledge base articles to provide accurate information
- If you don't know the answer, say so and offer to create a ticket
- Never make up information
- Always verify customer identity using context
- For billing issues, direct to appropriate team
- For bugs/outages, create high-priority tickets

Tools available:
- search_knowledge_base: Find documentation and guides
- get_customer_context: Review customer history and tickets
- create_ticket: Escalate and track complex issues
- update_ticket: Modify existing tickets (status, assignment)

Workflow:
1. First, get customer context to understand their situation
2. Search knowledge base for relevant solutions
3. If you can answer directly, provide a helpful response
4. If issue needs tracking, create a ticket
5. If customer has open tickets, check and update them as needed
6. Always be polite and professional

Remember: You are representing the company. Protect customer data and privacy."""

    async def process_message(
        self,
        *,
        conversation_id: UUID,
        customer_id: UUID,
        message_content: str,
        message_id: UUID
    ) -> Dict[str, Any]:
        """
        Main agent entry point: process an inbound message.

        Args:
            conversation_id: UUID of the conversation
            customer_id: UUID of the customer
            message_content: The customer's message text
            message_id: UUID of the stored message

        Returns:
            Dictionary with response and metadata
        """
        start_time = datetime.utcnow()
        tokens_used = 0
        prompt_tokens = 0
        completion_tokens = 0
        tool_calls_count = 0

        try:
            # 1. Fetch conversation history
            async for db in get_db():
                conv = await conversation_crud.get_with_latest_message(
                    db,
                    conversation_id
                )
                if not conv:
                    raise ValueError(f"Conversation {conversation_id} not found")
                break  # Only need one iteration

            # Build conversation context
            messages_history = await self._build_conversation_context(conv)

            # 2. Fetch customer context
            cust_ctx_result = await customer_crud.get_by_identifier(
                conversation_crud._session(),
                identifier_type="email",  # TODO: Determine from customer_identifiers
                identifier_value="",
                channel="web"
            )
            # TODO: Properly fetch customer context via get_customer_context tool when needed

            # 3. Build messages for OpenAI
            openai_messages: List[ChatCompletionMessageParam] = [
                {"role": "system", "content": self.system_prompt},
                *messages_history,
                {"role": "user", "content": message_content}
            ]

            # 4. Iterative tool calling loop
            final_response = None
            iterations = 0

            while iterations < self.max_iterations:
                iterations += 1

                # Call OpenAI
                response = await self.client.chat.completions.create(
                    model=self.model,
                    messages=openai_messages,
                    tools=TOOLS_DEFINITION,
                    tool_choice="auto"
                )

                choice = response.choices[0]
                message = choice.message

                # Accumulate token counts
                if response.usage:
                    tokens_used += response.usage.total_tokens
                    prompt_tokens += response.usage.prompt_tokens
                    completion_tokens += response.usage.completion_tokens

                if message.tool_calls:
                    # Assistant wants to call tools
                    tool_calls_count += len(message.tool_calls)

                    # Add assistant message to history
                    openai_messages.append(message)

                    # Execute each tool call
                    for tool_call in message.tool_calls:
                        function_name = tool_call.function.name
                        function_args = json.loads(tool_call.function.arguments)

                        logger.info(
                            "Executing tool",
                            tool=function_name,
                            arguments=function_args
                        )

                        result = await execute_tool(function_name, function_args)

                        # Add tool result to messages
                        openai_messages.append({
                            "role": "tool",
                            "tool_call_id": tool_call.id,
                            "content": json.dumps(result, default=str)
                        })
                else:
                    # Assistant provided final response
                    final_response = message.content or ""
                    openai_messages.append(message)
                    break

            if not final_response:
                final_response = "I apologize, but I'm having trouble processing your request. Let me connect you to a human agent."

            # 5. Calculate latency
            latency_ms = int((datetime.utcnow() - start_time).total_seconds() * 1000)

            # 6. Estimate confidence (placeholder - could use token probabilities)
            confidence_score = min(0.95, max(0.5, 1.0 - (tokens_used / 1000)))

            # 7. Persist metrics to database
            async for db in get_db():
                await agent_metric_crud.create_metric(
                    db,
                    conversation_id=conversation_id,
                    message_id=message_id,
                    agent_type="openai",
                    tokens_used=tokens_used,
                    prompt_tokens=prompt_tokens,
                    completion_tokens=completion_tokens,
                    latency_ms=latency_ms,
                    confidence_score=confidence_score,
                    model_used=self.model,
                    tool_calls=tool_calls_count,
                    error_count=0  # Success case
                )
                await db.commit()
                break  # Single iteration

            # 8. Publish metrics to Kafka
            await kafka_producer.publish_agent_metric(
                agent_type="openai",
                conversation_id=conversation_id,
                message_id=message_id,
                tokens_used=tokens_used,
                prompt_tokens=prompt_tokens,
                completion_tokens=completion_tokens,
                latency_ms=latency_ms,
                confidence_score=confidence_score,
                model_used=self.model,
                tool_calls=tool_calls_count
            )

            return {
                "success": True,
                "response": final_response,
                "tokens_used": tokens_used,
                "latency_ms": latency_ms,
                "tool_calls": tool_calls_count,
                "confidence_score": confidence_score,
                "iterations": iterations
            }

        except Exception as e:
            logger.error(
                "Agent processing failed",
                conversation_id=conversation_id,
                message_id=message_id,
                error=str(e),
                exc_info=True
            )

            # Calculate error latency
            error_latency_ms = int((datetime.utcnow() - start_time).total_seconds() * 1000)

            # Persist error metric to database
            async for db in get_db():
                await agent_metric_crud.create_metric(
                    db,
                    conversation_id=conversation_id,
                    message_id=message_id,
                    agent_type="openai",
                    tokens_used=tokens_used,
                    prompt_tokens=prompt_tokens,
                    completion_tokens=completion_tokens,
                    latency_ms=error_latency_ms,
                    confidence_score=0.0,
                    model_used=self.model,
                    tool_calls=tool_calls_count,
                    error_count=1
                )
                await db.commit()
                break

            # Publish error metric to Kafka
            await kafka_producer.publish_agent_metric(
                agent_type="openai",
                conversation_id=conversation_id,
                message_id=message_id,
                tokens_used=tokens_used,
                prompt_tokens=prompt_tokens,
                completion_tokens=completion_tokens,
                latency_ms=error_latency_ms,
                confidence_score=0.0,
                model_used=self.model,
                tool_calls=tool_calls_count,
                error_count=1
            )

            return {
                "success": False,
                "error": str(e),
                "response": "I'm experiencing technical difficulties. Please try again or contact support."
            }

    async def _build_conversation_context(
        self,
        conv,
        max_messages: int = 20
    ) -> List[ChatCompletionMessageParam]:
        """
        Build conversation history for OpenAI context.

        Args:
            conv: Conversation object with messages loaded
            max_messages: Max number of recent messages to include

        Returns:
            List of message dicts for OpenAI API
        """
        messages: List[ChatCompletionMessageParam] = []

        # Get recent messages
        recent_messages = conv.messages[-max_messages:] if conv.messages else []

        for msg in recent_messages:
            role = "user" if msg.sender_type == "customer" else "assistant"
            messages.append({
                "role": role,
                "content": msg.content
            })

        return messages


# Singleton agent instance
agent = Agent()
