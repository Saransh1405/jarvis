"""A free stand-in model for dry runs: the stub's behaviour, with tokens estimated
from text length (about 4 characters a token) so the report has numbers to show."""

import json
from typing import Any

from jarvis_ai.llm.stub import StubLLMProvider
from jarvis_ai.llm.usage import TokenUsage


def _estimate(value: Any) -> int:
    text = value if isinstance(value, str) else json.dumps(value, default=str)
    return max(1, len(text) // 4)


class EstimatingStub(StubLLMProvider):
    async def complete(self, message: str, system: str | None = None) -> str:
        reply = await super().complete(message, system)
        await self._record_usage("complete", TokenUsage(input_tokens=_estimate((system or "") + message), output_tokens=_estimate(reply)))
        return reply

    async def agent_turn(self, messages: list[dict[str, Any]], tools: list[dict[str, Any]]):
        turn = await super().agent_turn(messages, tools)
        out = turn.text or [{"name": c.name, "arguments": c.arguments} for c in turn.tool_calls]
        await self._record_usage("agent_turn", TokenUsage(input_tokens=_estimate(messages) + _estimate(tools), output_tokens=_estimate(out)))
        return turn
