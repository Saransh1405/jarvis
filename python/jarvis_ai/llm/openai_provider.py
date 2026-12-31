"""OpenAI chat completions provider."""

import json
from collections.abc import AsyncIterator
from typing import Any

from openai import AsyncOpenAI

from jarvis_ai.llm.agent_types import AgentTurn, ToolCall
from jarvis_ai.llm.base import DEFAULT_SYSTEM_PROMPT, LLMProvider
from jarvis_ai.llm.files import with_files
from jarvis_ai.llm.usage import from_openai


def _without_vendor_fields(messages: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Drop Gemini's extra tool-call fields, left in a chat's history after switching models."""
    return [
        {**m, "tool_calls": [{k: v for k, v in c.items() if k != "extra_content"} for c in m["tool_calls"]]}
        if m.get("tool_calls")
        else m
        for m in messages
    ]


def add_files(messages: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Put in the files each message names, the way Chat Completions takes them. from_bot is only for us, see groups/talk.py."""
    messages = [{k: v for k, v in m.items() if k != "from_bot"} if "from_bot" in m else m for m in messages]
    return [{**{k: v for k, v in m.items() if k != "files"}, "content": _content(m)} if m.get("files") else m for m in messages]


def _content(message: dict[str, Any]) -> list[dict[str, Any]]:
    files, words = with_files(message)
    parts: list[dict[str, Any]] = [{"type": "text", "text": words}]
    for f in files:
        link = f"data:{f.mime};base64,{f.base64}"
        if f.mime.startswith("image/"):
            parts.append({"type": "image_url", "image_url": {"url": link}})
        else:
            parts.append({"type": "file", "file": {"filename": f.name, "file_data": link}})
    return parts


def read_calls(choice) -> list[ToolCall]:
    """The tools it wants. One whose arguments stop in the middle is marked, since half an email must not be sent."""
    calls = choice.message.tool_calls or []
    found = []
    for n, call in enumerate(calls, 1):
        cut_off = n == len(calls) and getattr(choice, "finish_reason", None) == "length"
        try:
            arguments = json.loads(call.function.arguments or "{}")
        except ValueError:
            arguments, cut_off = {}, True
        found.append(ToolCall(call.id, call.function.name, arguments if isinstance(arguments, dict) else {}, cut_off))
    return found


class OpenAIProvider(LLMProvider):
    """OpenAI Chat Completions API (streaming + tool calling)."""

    reads_pdfs = True

    def __init__(
        self,
        api_key: str,
        model: str,
        *,
        base_url: str | None = None,
        provider_label: str = "openai",
    ) -> None:
        client_kwargs: dict[str, str] = {"api_key": api_key}
        if base_url:
            client_kwargs["base_url"] = base_url.rstrip("/") + "/"
        self._client = AsyncOpenAI(**client_kwargs)
        self._model = model
        self._provider_label = provider_label

    @property
    def name(self) -> str:
        return self._provider_label

    @property
    def model(self) -> str:
        return self._model

    def _messages(self, message: str, system: str | None) -> list[dict[str, str]]:
        return [
            {"role": "system", "content": system or DEFAULT_SYSTEM_PROMPT},
            {"role": "user", "content": message},
        ]

    async def list_models(self) -> list[str]:
        names = []
        async for m in self._client.models.list():
            supported = getattr(m, "supported_parameters", None)  # OpenRouter says what each can do
            if supported is None or "tools" in supported:
                names.append(m.id.removeprefix("models/"))
        return names

    async def complete(self, message: str, system: str | None = None) -> str:
        response = await self._client.chat.completions.create(
            model=self._model,
            messages=self._messages(message, system),
        )
        await self._record_usage("complete", from_openai(response.usage))
        content = response.choices[0].message.content
        return content or ""

    async def stream(self, message: str, system: str | None = None) -> AsyncIterator[str]:
        stream = await self._client.chat.completions.create(
            model=self._model,
            messages=self._messages(message, system),
            stream=True,
            stream_options={"include_usage": True},
        )
        usage = None
        async for chunk in stream:
            usage = getattr(chunk, "usage", None) or usage
            if not chunk.choices:
                continue
            delta = chunk.choices[0].delta.content
            if delta:
                yield delta
        await self._record_usage("stream", from_openai(usage))

    async def agent_turn(
        self,
        messages: list[dict[str, Any]],
        tools: list[dict[str, Any]],
    ) -> AgentTurn:
        response = await self._client.chat.completions.create(
            model=self._model,
            messages=add_files(_without_vendor_fields(messages)),
            tools=tools or None,
        )
        await self._record_usage("agent_turn", from_openai(response.usage))
        message = response.choices[0].message
        tool_calls = read_calls(response.choices[0])
        return AgentTurn(text=message.content, tool_calls=tool_calls)
