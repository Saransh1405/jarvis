"""Token metering: vendor parsing, cost, attribution, and failure isolation."""

import json
from datetime import datetime, timezone
from decimal import Decimal

import httpx
import pytest
from anthropic.types import Message
from openai import AsyncOpenAI

from jarvis_ai.config.settings import Settings
from jarvis_ai.conversations import InMemoryConversationsStore
from jarvis_ai.jobs.memory import InMemoryJobQueue
from jarvis_ai.jobs.worker import run_once
from jarvis_ai.llm.anthropic_provider import AnthropicProvider
from jarvis_ai.llm.factory import create_llm_provider
from jarvis_ai.llm.gemini_provider import GeminiProvider
from jarvis_ai.llm.openai_provider import OpenAIProvider
from jarvis_ai.llm.pricing import cost_usd
from jarvis_ai.llm.usage import TokenUsage, current_scope, usage_scope, usage_tally
from jarvis_ai.memory.embeddings import EMBEDDING_DIM, OpenAIEmbeddingProvider
from jarvis_ai.observability.usage_meter import InMemoryUsageMeter
from jarvis_ai.orchestrator.orchestrator import Orchestrator

MESSAGES = [{"role": "system", "content": "s"}, {"role": "user", "content": "hi"}]


def _http(*replies) -> httpx.AsyncClient:
    """Serve canned replies in order, repeating the last one."""
    queue = list(replies)

    def handler(_request: httpx.Request) -> httpx.Response:
        reply = queue.pop(0) if len(queue) > 1 else queue[0]
        if isinstance(reply, str):
            return httpx.Response(200, text=reply, headers={"content-type": "text/event-stream"})
        return httpx.Response(200, json=reply)

    return httpx.AsyncClient(transport=httpx.MockTransport(handler))


def _chat_reply(usage, message=None) -> dict:
    return {
        "id": "c1",
        "object": "chat.completion",
        "created": 0,
        "model": "gpt-4o-mini",
        "choices": [
            {
                "index": 0,
                "finish_reason": "stop",
                "message": message or {"role": "assistant", "content": "ok"},
            }
        ],
        "usage": usage,
    }


USAGE = {
    "prompt_tokens": 1000,
    "completion_tokens": 100,
    "total_tokens": 1100,
    "prompt_tokens_details": {"cached_tokens": 400},
}


def _openai(*replies, cls=OpenAIProvider, model="gpt-4o-mini"):
    provider = cls(api_key="sk-test", model=model)
    provider._client = AsyncOpenAI(api_key="sk-test", http_client=_http(*replies))
    provider.meter = InMemoryUsageMeter()
    return provider


@pytest.mark.asyncio
async def test_openai_agent_turn_and_complete_are_metered():
    provider = _openai(_chat_reply(USAGE))
    await provider.agent_turn(MESSAGES, [])
    await provider.complete("hi")
    events = provider.meter.events
    assert [event.operation for event in events] == ["agent_turn", "complete"]
    assert events[0].usage == TokenUsage(input_tokens=1000, output_tokens=100, cached_tokens=400)
    # 600 fresh at 0.15 + 400 cached at 0.075 + 100 out at 0.60, per million
    assert events[0].cost_usd == Decimal("0.00018")


@pytest.mark.asyncio
async def test_openai_stream_reads_usage_from_the_final_chunk():
    base = {"id": "c1", "object": "chat.completion.chunk", "created": 0, "model": "gpt-4o-mini"}
    delta = {"index": 0, "delta": {"content": "hey"}, "finish_reason": None}
    chunks = [{**base, "choices": [delta]}, {**base, "choices": [], "usage": USAGE}]
    body = "".join(f"data: {json.dumps(chunk)}\n\n" for chunk in chunks) + "data: [DONE]\n\n"
    provider = _openai(body)
    assert [text async for text in provider.stream("hi")] == ["hey"]
    assert [event.usage.input_tokens for event in provider.meter.events] == [1000]


@pytest.mark.asyncio
async def test_gemini_counts_thinking_tokens_and_leaves_unlisted_price_unknown():
    usage = {"prompt_tokens": 10, "completion_tokens": 5, "total_tokens": 45}
    provider = _openai(_chat_reply(usage), cls=GeminiProvider, model="unlisted-model")
    await provider.agent_turn(MESSAGES, [])
    event = provider.meter.events[0]
    assert event.provider == "gemini"
    assert event.usage.output_tokens == 35
    assert event.cost_usd is None


@pytest.mark.asyncio
async def test_anthropic_folds_cache_tokens_into_input():
    provider = AnthropicProvider(api_key="k", model="claude-test")
    reply = {
        "id": "m1",
        "type": "message",
        "role": "assistant",
        "model": "claude-test",
        "content": [{"type": "text", "text": "ok"}],
        "stop_reason": "end_turn",
        "stop_sequence": None,
        "usage": {
            "input_tokens": 50,
            "cache_read_input_tokens": 300,
            "cache_creation_input_tokens": 20,
            "output_tokens": 7,
        },
    }

    async def create(**_kwargs):
        return Message.model_validate(reply)

    provider._client.messages.create = create
    provider.meter = InMemoryUsageMeter()
    await provider.complete("hi")
    assert provider.meter.events[0].usage == TokenUsage(
        input_tokens=370, output_tokens=7, cached_tokens=300, cache_write_tokens=20
    )


@pytest.mark.asyncio
async def test_embeddings_are_metered():
    meter = InMemoryUsageMeter()
    embedder = OpenAIEmbeddingProvider("sk-test", meter=meter)
    reply = {
        "object": "list",
        "model": "text-embedding-3-small",
        "data": [{"object": "embedding", "index": 0, "embedding": [0.1] * EMBEDDING_DIM}],
        "usage": {"prompt_tokens": 12, "total_tokens": 12},
    }
    embedder._client = AsyncOpenAI(api_key="sk-test", http_client=_http(reply))
    await embedder.embed("hello")
    assert meter.events[0].operation == "embed"
    assert meter.events[0].usage == TokenUsage(input_tokens=12)


@pytest.mark.asyncio
async def test_missing_usage_is_warned_about_not_recorded_as_zero(caplog):
    provider = _openai(_chat_reply(None))
    await provider.complete("hi")
    assert provider.meter.events == []
    assert "llm_usage missing" in caplog.text


@pytest.mark.asyncio
async def test_meter_failure_does_not_break_the_reply():
    class BrokenMeter:
        async def record(self, event):
            raise RuntimeError("db down")

    provider = _openai(_chat_reply(USAGE))
    provider.meter = BrokenMeter()
    assert await provider.complete("hi") == "ok"


@pytest.mark.asyncio
async def test_chat_records_every_turn_against_user_and_new_conversation():
    tool_call = {
        "role": "assistant",
        "content": None,
        "tool_calls": [
            {
                "id": "t1",
                "type": "function",
                "function": {"name": "calculator", "arguments": '{"expression": "2+2"}'},
            }
        ],
    }
    provider = _openai(_chat_reply(USAGE, tool_call), _chat_reply(USAGE))
    orchestrator = Orchestrator(
        Settings(llm_provider="stub"),
        llm=provider,
        conversations=InMemoryConversationsStore(),
    )
    reply = await orchestrator.chat("please work out my total", user_id="u1")
    scopes = [event.scope for event in provider.meter.events]
    assert len(scopes) == 2
    assert {(s.step_type, s.user_id, s.conversation_id) for s in scopes} == {
        ("chat", "u1", reply["conversation_id"])
    }
    assert current_scope().user_id is None


@pytest.mark.asyncio
async def test_worker_attributes_calls_to_the_job():
    provider = _openai(_chat_reply(USAGE))
    queue = InMemoryJobQueue()
    now = datetime.now(timezone.utc)
    await queue.enqueue(
        kind="memory_extract", user_id="u2", run_at=now, payload={"conversation_id": "c9"}
    )

    async def handler(_job):
        await provider.complete("hi")

    await run_once(queue, {"memory_extract": handler}, now=now)
    scope = provider.meter.events[0].scope
    assert (scope.step_type, scope.user_id, scope.conversation_id) == ("memory_extract", "u2", "c9")


def test_nested_scope_inherits_and_restores():
    with usage_scope("chat", user_id="u1", task_id="t1"):
        with usage_scope("summary"):
            assert (current_scope().step_type, current_scope().task_id) == ("summary", "t1")
        assert current_scope().step_type == "chat"
    assert current_scope().step_type == "unknown"


def test_unknown_model_cost_is_none_not_zero():
    assert cost_usd("unlisted-model", TokenUsage(input_tokens=5)) is None


def test_factory_attaches_meter():
    meter = InMemoryUsageMeter()
    settings = Settings(llm_provider="openai", openai_api_key="sk-test")
    assert create_llm_provider(settings, meter).meter is meter


def test_gemini_calls_have_a_cost():
    usage = TokenUsage(input_tokens=1_000_000, output_tokens=100_000, cached_tokens=400_000)
    assert cost_usd("gemini-3.5-flash-lite", usage) == Decimal("0.442")  # 0.6 * 0.30 + 0.4 * 0.03 + 0.1 * 2.50


def test_announced_price_change_starts_on_its_day():
    usage = TokenUsage(input_tokens=1_000_000)
    assert cost_usd("gemini-3.8-flash", usage, datetime(2026, 12, 31, 23, 59, tzinfo=timezone.utc)) == Decimal("0.75")
    assert cost_usd("gemini-3.8-flash", usage, datetime(2027, 1, 1, tzinfo=timezone.utc)) == Decimal("1.50")


def test_very_long_prompts_cost_more_on_pro():
    assert cost_usd("gemini-3.1-pro-preview", TokenUsage(input_tokens=200_000)) == Decimal("0.4")
    assert cost_usd("gemini-3.1-pro-preview", TokenUsage(input_tokens=200_001)) == Decimal("0.800004")


@pytest.mark.asyncio
async def test_gemini_spending_reaches_the_task_tally():
    provider = _openai(_chat_reply(USAGE), cls=GeminiProvider, model="gemini-3.5-flash-lite")
    with usage_tally() as tally:
        await provider.agent_turn(MESSAGES, [])
    assert tally.unpriced_calls == 0 and tally.cost_usd == provider.meter.events[0].cost_usd > 0
