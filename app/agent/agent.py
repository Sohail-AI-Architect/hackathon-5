"""
AI Agent Core

OpenAI-compatible function-calling agent (via OpenRouter) that processes
inbound customer messages, executes tools, persists metrics, and returns a
customer-facing response.
"""

from __future__ import annotations

import json
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional
from uuid import UUID

from openai import AsyncOpenAI
from openai.types.chat import ChatCompletionMessageParam

from app.core.config import settings
from app.core.database import session_scope
from app.core.logging_config import get_logger
from app.crud import agent_metric as agent_metric_crud
from app.crud import conversation as conversation_crud
from app.events import kafka_producer

from .tools import TOOLS_DEFINITION, execute_tool

logger = get_logger(__name__)


class Agent:
    """
    AI Agent that processes customer messages and takes actions.

    Flow: load conversation history -> run function-calling loop -> execute
    tools -> return final response -> persist metrics to DB and Kafka.
    """

    def __init__(
        self,
        client: Optional[Any] = None,
        model: Optional[str] = None,
        max_iterations: int = 5,
        system_prompt: Optional[str] = None,
    ) -> None:
        if client is None:
            headers: Dict[str, str] = {}
            if settings.OPENROUTER_HTTP_REFERER:
                headers["HTTP-Referer"] = settings.OPENROUTER_HTTP_REFERER
            if settings.OPENROUTER_X_TITLE:
                headers["X-Title"] = settings.OPENROUTER_X_TITLE
            client = AsyncOpenAI(
                api_key=settings.OPENROUTER_API_KEY,
                base_url=settings.OPENROUTER_BASE_URL,
                default_headers=headers if headers else None,
            )

        self.client = client
        self.model = model or settings.LLM_MODEL
        self.max_iterations = max_iterations
        self.system_prompt = system_prompt or (
            "You are a helpful Customer Success Assistant for a SaaS company.\n\n"
            "Your responsibilities:\n"
            "- Answer customer questions accurately using the knowledge base\n"
            "- Provide step-by-step solutions for technical issues\n"
            "- Escalate complex issues to human agents when needed\n"
            "- Create tickets for issues that require tracking or follow-up\n"
            "- Maintain a professional, friendly tone\n\n"
            "Guidelines:\n"
            "- Be concise but thorough\n"
            "- Use knowledge base articles to provide accurate information\n"
            "- If you don't know the answer, say so and offer to create a ticket\n"
            "- Never make up information\n"
            "- Always verify customer identity using context\n"
            "- For billing issues, direct to appropriate team\n"
            "- For bugs/outages, create high-priority tickets\n\n"
            "Tools available:\n"
            "- search_knowledge_base: Find documentation and guides\n"
            "- get_customer_context: Review customer history and tickets\n"
            "- create_ticket: Escalate and track complex issues\n"
            "- update_ticket: Modify existing tickets (status, assignment)\n\n"
            "Workflow:\n"
            "1. First, get customer context to understand their situation\n"
            "2. Search knowledge base for relevant solutions\n"
            "3. If you can answer directly, provide a helpful response\n"
            "4. If issue needs tracking, create a ticket\n"
            "5. If customer has open tickets, check and update them as needed\n"
            "6. Always be polite and professional\n\n"
            "Remember: You are representing the company. Protect customer data and privacy."
        )

    async def _load_history(
        self,
        conversation_id: UUID,
        message_id: UUID,
    ) -> List[ChatCompletionMessageParam]:
        """Load prior conversation messages in an isolated, short-lived session."""
        async with session_scope() as db:
            conv = await conversation_crud.get_with_latest_message(db, conversation_id)
            if not conv:
                raise ValueError(f"Conversation {conversation_id} not found")
            return self._build_conversation_context(conv, exclude_message_id=message_id)

    async def process_message(
        self,
        *,
        conversation_id: UUID,
        customer_id: UUID,
        message_content: str,
        message_id: UUID,
    ) -> Dict[str, Any]:
        """Process one inbound message and return response + metadata."""
        del customer_id  # Customer identity is resolved via conversation ownership.
        start_time = datetime.now(timezone.utc)
        tokens_used = 0
        prompt_tokens = 0
        completion_tokens = 0
        tool_calls_count = 0
        iterations = 0

        try:
            # 1. Fetch conversation history (session closed before LLM calls)
            messages_history = await self._load_history(conversation_id, message_id)

            # 2. Build OpenAI-compatible message list
            openai_messages: List[Dict[str, Any]] = [
                {"role": "system", "content": self.system_prompt},
                *messages_history,
                {"role": "user", "content": message_content},
            ]

            # 3. Iterative tool-calling loop
            final_response: Optional[str] = None
            while iterations < self.max_iterations:
                iterations += 1
                response = await self.client.chat.completions.create(
                    model=self.model,
                    messages=openai_messages,
                    tools=TOOLS_DEFINITION,
                    tool_choice="auto",
                )
                choice = response.choices[0]
                message = choice.message

                usage = getattr(response, "usage", None)
                if usage:
                    tokens_used += getattr(usage, "total_tokens", 0) or 0
                    prompt_tokens += getattr(usage, "prompt_tokens", 0) or 0
                    completion_tokens += getattr(usage, "completion_tokens", 0) or 0

                tool_calls = getattr(message, "tool_calls", None) or []
                if tool_calls:
                    tool_calls_count += len(tool_calls)
                    openai_messages.append(
                        {
                            "role": "assistant",
                            "content": message.content or "",
                            "tool_calls": [
                                {
                                    "id": tc.id,
                                    "type": "function",
                                    "function": {
                                        "name": tc.function.name,
                                        "arguments": tc.function.arguments or "{}",
                                    },
                                }
                                for tc in tool_calls
                            ],
                        }
                    )

                    for tool_call in tool_calls:
                        function_name = tool_call.function.name
                        raw_args = tool_call.function.arguments or "{}"
                        try:
                            function_args = (
                                raw_args if isinstance(raw_args, dict) else json.loads(raw_args)
                            )
                            if not isinstance(function_args, dict):
                                function_args = {}
                        except (TypeError, json.JSONDecodeError):
                            function_args = {}

                        logger.info(
                            "Executing tool",
                            tool=function_name,
                            arguments=function_args,
                        )
                        result = await execute_tool(function_name, function_args)
                        openai_messages.append(
                            {
                                "role": "tool",
                                "tool_call_id": tool_call.id,
                                "content": json.dumps(result, default=str),
                            }
                        )
                else:
                    final_response = message.content or ""
                    openai_messages.append({"role": "assistant", "content": final_response})
                    break

            if not final_response:
                final_response = (
                    "I apologize, but I'm having trouble processing your request. "
                    "Let me connect you to a human agent."
                )

            latency_ms = int((datetime.now(timezone.utc) - start_time).total_seconds() * 1000)
            confidence_score = min(0.95, max(0.5, 1.0 - (tokens_used / 1000)))

            metric: Dict[str, Any] = {
                "conversation_id": conversation_id,
                "message_id": message_id,
                "agent_type": "openai",
                "tokens_used": tokens_used,
                "prompt_tokens": prompt_tokens,
                "completion_tokens": completion_tokens,
                "latency_ms": latency_ms,
                "confidence_score": confidence_score,
                "model_used": self.model,
                "tool_calls": tool_calls_count,
                "error_count": 0,
            }

            # 4. Persist metrics in a short transaction
            async with session_scope() as db:
                await agent_metric_crud.create_metric(db, **metric)

            await self._publish_metric_safely(**metric)

            logger.info(
                "Agent response generated",
                conversation_id=str(conversation_id),
                message_id=str(message_id),
                tokens_used=tokens_used,
                tool_calls=tool_calls_count,
                latency_ms=latency_ms,
                iterations=iterations,
            )

            return {
                "success": True,
                "response": final_response,
                "tokens_used": tokens_used,
                "latency_ms": latency_ms,
                "tool_calls": tool_calls_count,
                "confidence_score": confidence_score,
                "iterations": iterations,
            }

        except Exception as e:
            error_latency_ms = int(
                (datetime.now(timezone.utc) - start_time).total_seconds() * 1000
            )
            logger.error(
                "Agent processing failed",
                conversation_id=str(conversation_id),
                message_id=str(message_id),
                error=str(e),
                exc_info=True,
            )

            error_metric: Dict[str, Any] = {
                "conversation_id": conversation_id,
                "message_id": message_id,
                "agent_type": "openai",
                "tokens_used": tokens_used,
                "prompt_tokens": prompt_tokens,
                "completion_tokens": completion_tokens,
                "latency_ms": error_latency_ms,
                "confidence_score": 0.0,
                "model_used": self.model,
                "tool_calls": tool_calls_count,
                "error_count": 1,
            }

            # Best-effort error metric (never masks the original failure)
            try:
                async with session_scope() as db:
                    await agent_metric_crud.create_metric(db, **error_metric)
            except Exception:
                logger.warning(
                    "Failed to persist agent error metric",
                    conversation_id=str(conversation_id),
                )

            await self._publish_metric_safely(**error_metric)

            return {
                "success": False,
                "error": str(e),
                "response": (
                    "I'm experiencing technical difficulties. "
                    "Please try again or contact support."
                ),
            }

    async def _publish_metric_safely(self, **metric: Any) -> None:
        """Publish metrics to Kafka without failing the customer response."""
        try:
            await kafka_producer.publish_agent_metric(**metric)
        except Exception as e:
            logger.warning("Failed to publish agent metric to Kafka", error=str(e))

    def _build_conversation_context(
        self,
        conv: Any,
        max_messages: int = 20,
        exclude_message_id: Optional[UUID] = None,
    ) -> List[ChatCompletionMessageParam]:
        """Build chronological conversation history for the model."""
        messages: List[ChatCompletionMessageParam] = []
        history = list(getattr(conv, "messages", None) or [])
        if exclude_message_id is not None:
            history = [m for m in history if getattr(m, "id", None) != exclude_message_id]

        epoch = datetime.min.replace(tzinfo=timezone.utc)
        history.sort(key=lambda m: getattr(m, "created_at", None) or epoch)
        recent_messages = history[-max_messages:]

        role_map = {"customer": "user", "agent": "assistant", "system": "system"}
        for msg in recent_messages:
            role = role_map.get(getattr(msg, "sender_type", ""), "assistant")
            messages.append({"role": role, "content": msg.content})
        return messages


# Singleton agent instance
agent = Agent()
