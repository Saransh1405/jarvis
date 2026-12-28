"""Anthropic Messages API provider."""

import json
from collections.abc import AsyncIterator
from dataclasses import replace
from typing import Any

from anthropic import AsyncAnthropic

from jarvis_ai.llm.agent_types import AgentTurn, ToolCall
from jarvis_ai.llm.base import DEFAULT_SYSTEM_PROMPT, LLMProvider
from jarvis_ai.llm.files import with_files
from jarvis_ai.llm.usage import from_anthropic


def _content(item: dict[str, Any]) -> str | list[dict[str, Any]]:
    """A user message, with the files it names."""
    if not item.get("files"):
        return item.get("content", "")
    files, words = with_files(item)
    return [
        *(
            {
                "type": "image" if f.mime.startswith("image/") else "document",
                "source": {"type": "base64", "media_type": f.mime, "data": f.base64},
            }
            for f in files
        ),
        {"type": "text", "text": words},
    ]


class AnthropicProvider(LLMProvider):
    """Anthropic Claude Messages API (streaming + tool use)."""

    reads_pdfs = True

    def __init__(
        self, api_key: str, model: str, max_tokens: int = 4096, base_url: str | None = None
    ) -> None:
        self._client = AsyncAnthropic(api_key=api_key, base_url=base_url)
        self._model = model
        self._max_tokens = max_tokens

    @property
    def name(self) -> str:
        return "anthropic"

    @property
    def model(self) -> str:
        return self._model

    def _to_anthropic_tools(self, tools: list[dict[str, Any]]) -> list[dict[str, Any]]:
        converted: list[dict[str, Any]] = []
        for tool in tools:
            fn = tool.get("function", {})
            converted.append(
                {
                    "name": fn.get("name", ""),
                    "description": fn.get("description", ""),
                    "input_schema": fn.get("parameters", {"type": "object", "properties": {}}),
                }
            )
        return converted

    def _split_messages(
        self, messages: list[dict[str, Any]]
    ) -> tuple[str, list[dict[str, Any]]]:
        system = DEFAULT_SYSTEM_PROMPT
        anthropic_messages: list[dict[str, Any]] = []

        for item in messages:
            role = item.get("role")
            if role == "system":
                system = str(item.get("content", system))
                continue

            if role == "user":
                anthropic_messages.append(
                    {"role": "user", "content": _content(item)}
                )
                continue

            if role == "assistant":
                content: list[dict[str, Any]] = []
                if item.get("content"):
                    content.append({"type": "text", "text": item["content"]})
                for call in item.get("tool_calls", []):
                    fn = call.get("function", {})
                    content.append(
                        {
                            "type": "tool_use",
                            "id": call["id"],
                            "name": fn.get("name", ""),
                            "input": json.loads(fn.get("arguments", "{}")),
                        }
                    )
                anthropic_messages.append({"role": "assistant", "content": content})
                continue

            if role == "tool":
                anthropic_messages.append(
                    {
                        "role": "user",
                        "content": [
                            {
                                "type": "tool_result",
                                "tool_use_id": item.get("tool_call_id", ""),
                                "content": item.get("content", ""),
                            }
                        ],
                    }
                )

        # A file is sent again with every step and every later message. Keeping it at Anthropic for
        # a few minutes makes those far cheaper.
        blocks = [b for m in anthropic_messages if isinstance(m["content"], list) for b in m["content"]]
        if sent := [b for b in blocks if b["type"] in ("image", "document")]:
            sent[-1]["cache_control"] = {"type": "ephemeral"}
        return system, anthropic_messages

    async def list_models(self) -> list[str]:
        return [m.id async for m in self._client.models.list(limit=1000)]

    async def complete(self, message: str, system: str | None = None) -> str:
        response = await self._client.messages.create(
            model=self._model,
            max_tokens=self._max_tokens,
            system=system or DEFAULT_SYSTEM_PROMPT,
            messages=[{"role": "user", "content": message}],
        )
        await self._record_usage("complete", from_anthropic(response.usage))
        parts: list[str] = []
        for block in response.content:
            if block.type == "text":
                parts.append(block.text)
        return "".join(parts)

    async def stream(self, message: str, system: str | None = None) -> AsyncIterator[str]:
        async with self._client.messages.stream(
            model=self._model,
            max_tokens=self._max_tokens,
            system=system or DEFAULT_SYSTEM_PROMPT,
            messages=[{"role": "user", "content": message}],
        ) as stream:
            async for text in stream.text_stream:
                yield text
            final = await stream.get_final_message()
        await self._record_usage("stream", from_anthropic(final.usage))

    async def agent_turn(
        self,
        messages: list[dict[str, Any]],
        tools: list[dict[str, Any]],
    ) -> AgentTurn:
        system, anthropic_messages = self._split_messages(messages)
        response = await self._client.messages.create(
            model=self._model,
            max_tokens=self._max_tokens,
            system=system,
            messages=anthropic_messages,
            tools=self._to_anthropic_tools(tools) if tools else None,
        )
        await self._record_usage("agent_turn", from_anthropic(response.usage))

        text_parts: list[str] = []
        tool_calls: list[ToolCall] = []
        for block in response.content:
            if block.type == "text":
                text_parts.append(block.text)
            if block.type == "tool_use":
                tool_calls.append(
                    ToolCall(
                        id=block.id,
                        name=block.name,
                        arguments=dict(block.input),
                    )
                )

        if getattr(response, "stop_reason", None) == "max_tokens" and tool_calls and response.content[-1].type == "tool_use":
            tool_calls[-1] = replace(tool_calls[-1], cut_off=True)
        text = "".join(text_parts) if text_parts else None
        return AgentTurn(text=text, tool_calls=tool_calls)
