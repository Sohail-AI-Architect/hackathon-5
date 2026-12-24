"""Agent loop, persistence, fallback, and tool registry tests (mocked externals)."""

from __future__ import annotations

import json
import uuid
from contextlib import asynccontextmanager
from types import SimpleNamespace

import pytest

from app.agent import agent as agent_module
from app.agent import tools as tools_module
from app.agent.agent import Agent


class FakeCompletions:
    def __init__(self, responses):
        self._responses = list(responses)
        self.calls = []

    async def create(self, **kwargs):
        snapshot = dict(kwargs)
        if "messages" in snapshot:
            snapshot["messages"] = list(snapshot["messages"])
        self.calls.append(snapshot)
        if not self._responses:
            raise AssertionError("No fake LLM response left")
        response = self._responses.pop(0)
        if isinstance(response, Exception):
            raise response
        return response


class FakeClient:
    def __init__(self, responses):
        self.completions = FakeCompletions(responses)
        self.chat = SimpleNamespace(completions=self.completions)


def _llm_response(content=None, tool_calls=None, total=100, prompt=60, completion=40):
    message = SimpleNamespace(content=content, tool_calls=tool_calls)
    return SimpleNamespace(
        choices=[SimpleNamespace(message=message)],
        usage=SimpleNamespace(
            total_tokens=total, prompt_tokens=prompt, completion_tokens=completion
        ),
    )


def _tool_call(call_id="call_1", name="search_knowledge_base", arguments='{"query":"reset"}'):
    return SimpleNamespace(
        id=call_id,
        function=SimpleNamespace(name=name, arguments=arguments),
    )


def _patch_agent_infrastructure(monkeypatch):
    events = {"metrics_db": [], "metrics_kafka": []}

    @asynccontextmanager
    async def fake_session_scope():
        yield SimpleNamespace(name="fake-session")

    async def fake_create_metric(_db, **kwargs):
        events["metrics_db"].append(kwargs)
        return SimpleNamespace(**kwargs)

    async def fake_publish_metric(**kwargs):
        events["metrics_kafka"].append(kwargs)

    monkeypatch.setattr(agent_module, "session_scope", fake_session_scope)
    monkeypatch.setattr(agent_module.agent_metric_crud, "create_metric", fake_create_metric)
    monkeypatch.setattr(
        agent_module.kafka_producer, "publish_agent_metric", fake_publish_metric
    )
    return events


async def _make_agent(monkeypatch, responses, history=None):
    events = _patch_agent_infrastructure(monkeypatch)
    client = FakeClient(responses)
    instance = Agent(client=client, model="test/model", max_iterations=4)

    async def fake_load_history(conversation_id, message_id):
        return list(history or [])

    monkeypatch.setattr(instance, "_load_history", fake_load_history)
    return instance, client, events


async def test_agent_success_without_tools(monkeypatch):
    instance, client, events = await _make_agent(
        monkeypatch, [_llm_response(content="Reset your password from Settings.")]
    )
    conversation_id = uuid.uuid4()
    message_id = uuid.uuid4()

    result = await instance.process_message(
        conversation_id=conversation_id,
        customer_id=uuid.uuid4(),
        message_content="How do I reset my password?",
        message_id=message_id,
    )

    assert result["success"] is True
    assert result["response"] == "Reset your password from Settings."
    assert result["tokens_used"] == 100
    assert result["tool_calls"] == 0
    assert result["iterations"] == 1
    assert 0.5 <= result["confidence_score"] <= 0.95

    sent_messages = client.completions.calls[0]["messages"]
    assert sent_messages[0]["role"] == "system"
    assert sent_messages[-1] == {"role": "user", "content": "How do I reset my password?"}
    assert client.completions.calls[0]["model"] == "test/model"
    assert client.completions.calls[0]["tool_choice"] == "auto"

    assert len(events["metrics_db"]) == 1
    metric = events["metrics_db"][0]
    assert metric["conversation_id"] == conversation_id
    assert metric["message_id"] == message_id
    assert metric["tokens_used"] == 100
    assert metric["prompt_tokens"] == 60
    assert metric["completion_tokens"] == 40
    assert metric["tool_calls"] == 0
    assert metric["error_count"] == 0
    assert events["metrics_kafka"] == [metric]


async def test_agent_tool_calling_loop_uses_openai_compatible_dicts(monkeypatch):
    instance, client, _events = await _make_agent(
        monkeypatch,
        [
            _llm_response(content=None, tool_calls=[_tool_call()], total=50),
            _llm_response(content="Found the article.", total=25),
        ],
    )
    tool_calls_seen = []

    async def fake_execute_tool(name, arguments):
        tool_calls_seen.append((name, arguments))
        return {"success": True, "count": 1, "results": [{"title": "Reset Password"}]}

    monkeypatch.setattr(agent_module, "execute_tool", fake_execute_tool)

    result = await instance.process_message(
        conversation_id=uuid.uuid4(),
        customer_id=uuid.uuid4(),
        message_content="How do I reset my password?",
        message_id=uuid.uuid4(),
    )

    assert result["success"] is True
    assert result["response"] == "Found the article."
    assert result["tool_calls"] == 1
    assert result["iterations"] == 2
    assert tool_calls_seen == [
        ("search_knowledge_base", {"query": "reset"}),
    ]

    second_call_messages = client.completions.calls[1]["messages"]
    assert all(isinstance(message, dict) for message in second_call_messages)
    assistant_tool_msg = second_call_messages[-2]
    assert assistant_tool_msg["role"] == "assistant"
    assert assistant_tool_msg["tool_calls"][0]["id"] == "call_1"
    assert assistant_tool_msg["tool_calls"][0]["function"]["name"] == "search_knowledge_base"
    tool_result_msg = second_call_messages[-1]
    assert tool_result_msg["role"] == "tool"
    assert tool_result_msg["tool_call_id"] == "call_1"
    assert json.loads(tool_result_msg["content"])["count"] == 1


async def test_agent_handles_invalid_tool_arguments_json(monkeypatch):
    instance, _client, _events = await _make_agent(
        monkeypatch,
        [
            _llm_response(tool_calls=[_tool_call(arguments="{not-json")]),
            _llm_response(content="Done"),
        ],
    )
    seen = []

    async def fake_execute_tool(name, arguments):
        seen.append((name, arguments))
        return {"success": False, "error": "missing query"}

    monkeypatch.setattr(agent_module, "execute_tool", fake_execute_tool)
    result = await instance.process_message(
        conversation_id=uuid.uuid4(),
        customer_id=uuid.uuid4(),
        message_content="Hello",
        message_id=uuid.uuid4(),
    )
    assert result["success"] is True
    assert seen == [("search_knowledge_base", {})]


async def test_agent_falls_back_after_max_iterations(monkeypatch):
    instance, _client, _events = await _make_agent(
        monkeypatch,
        [_llm_response(tool_calls=[_tool_call(call_id=f"call_{i}")]) for i in range(2)],
    )
    instance.max_iterations = 2

    async def fake_load(cid, mid):
        return []

    monkeypatch.setattr(instance, "_load_history", fake_load)

    async def fake_execute_tool(_name, _arguments):
        return {"success": True}

    monkeypatch.setattr(agent_module, "execute_tool", fake_execute_tool)
    result = await instance.process_message(
        conversation_id=uuid.uuid4(),
        customer_id=uuid.uuid4(),
        message_content="Loop forever",
        message_id=uuid.uuid4(),
    )
    assert result["success"] is True
    assert "trouble processing" in result["response"].lower()
    assert result["iterations"] == 2


async def test_agent_failure_persists_error_metric_and_returns_safe_response(monkeypatch):
    instance, _client, events = await _make_agent(
        monkeypatch, [RuntimeError("upstream provider timeout")]
    )
    result = await instance.process_message(
        conversation_id=uuid.uuid4(),
        customer_id=uuid.uuid4(),
        message_content="Hello",
        message_id=uuid.uuid4(),
    )
    assert result["success"] is False
    assert result["response"] == (
        "I'm experiencing technical difficulties. Please try again or contact support."
    )
    assert "upstream provider timeout" in result["error"]
    assert len(events["metrics_db"]) == 1
    metric = events["metrics_db"][0]
    assert metric["error_count"] == 1
    assert metric["confidence_score"] == 0.0
    assert len(events["metrics_kafka"]) == 1


async def test_agent_metric_persistence_failure_does_not_mask_result(monkeypatch):
    instance, _client, _events = await _make_agent(
        monkeypatch, [_llm_response(content="Still working")]
    )

    async def broken_metric(_db, **_kwargs):
        raise RuntimeError("metrics db unavailable")

    monkeypatch.setattr(agent_module.agent_metric_crud, "create_metric", broken_metric)
    result = await instance.process_message(
        conversation_id=uuid.uuid4(),
        customer_id=uuid.uuid4(),
        message_content="Hello",
        message_id=uuid.uuid4(),
    )
    # Metric persistence is inside the main try block, so failure is handled as an error
    # response rather than crashing the worker.
    assert result["success"] is False
    assert "technical difficulties" in result["response"]


def test_build_conversation_context_orders_filters_and_limits():
    from datetime import datetime, timedelta, timezone

    base = datetime(2026, 1, 1, tzinfo=timezone.utc)
    messages = [
        SimpleNamespace(
            id=uuid.uuid4(),
            sender_type=sender,
            content=content,
            created_at=base + timedelta(minutes=index),
        )
        for index, (sender, content) in enumerate(
            [("customer", "m1"), ("agent", "m2"), ("system", "m3"), ("agent", "m4")]
        )
    ]
    excluded = messages[1]
    conv = SimpleNamespace(messages=list(reversed(messages)))
    agent = Agent(client=SimpleNamespace(), model="test/model")
    context = agent._build_conversation_context(
        conv, max_messages=2, exclude_message_id=excluded.id
    )
    # Excludes m2, keeps latest 2 of remaining (m3, m4) in chronological order.
    assert context == [
        {"role": "system", "content": "m3"},
        {"role": "assistant", "content": "m4"},
    ]


def test_tools_definition_and_execute_tool_validation():
    names = {tool["function"]["name"] for tool in tools_module.TOOLS_DEFINITION}
    assert names == {
        "create_ticket",
        "update_ticket",
        "search_knowledge_base",
        "get_customer_context",
    }
    for tool in tools_module.TOOLS_DEFINITION:
        parameters = tool["function"]["parameters"]
        assert parameters["type"] == "object"
        assert "properties" in parameters


async def test_execute_tool_unknown_and_invalid_uuid():
    unknown = await tools_module.execute_tool("does_not_exist", {})
    assert unknown == {"success": False, "error": "Unknown tool: does_not_exist"}

    invalid = await tools_module.execute_tool(
        "create_ticket", {"conversation_id": "not-a-uuid", "customer_id": "nope"}
    )
    assert invalid["success"] is False
    assert "error" in invalid


@pytest.mark.parametrize(
    "update,expected",
    [
        ({"include_conversations": True}, True),
        ({"include_conversations": False}, False),
    ],
)
def test_get_customer_context_input_defaults_validate(update, expected):
    schema = tools_module.GetCustomerContextInput(
        customer_id=str(uuid.uuid4()), **update
    )
    assert schema.include_conversations is expected
