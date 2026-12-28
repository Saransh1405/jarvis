"""Tool interface shared by all JARVIS tools."""

from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from typing import Any

from jarvis_ai.policy.policy import Tier
from jarvis_ai.tools.context import ToolContext

SyncToolHandler = Callable[[dict[str, Any], ToolContext], str]
AsyncToolHandler = Callable[[dict[str, Any], ToolContext], Awaitable[str]]
Prepare = Callable[[dict[str, Any], ToolContext], Awaitable[dict[str, Any]]]


class NotPossible(Exception):
    """A tool's prepare found there is nothing to approve. Says what the model should tell or ask the user."""


@dataclass(frozen=True)
class Tool:
    """A callable capability the agent can invoke."""

    name: str
    description: str
    tier: Tier
    parameters: dict[str, Any]
    run: SyncToolHandler | None = None
    async_run: AsyncToolHandler | None = None
    interactive: bool = False  # needs a model watching: never a planned step on its own, and slow after approval
    prepare: Prepare | None = None  # turns the model's arguments into what the user is asked to approve
    always_ask: Callable[[dict[str, Any]], bool] | None = None  # with these arguments it needs a yes, even when the user allowed the tool
    final: bool = False  # once approved, its result is the answer to the user, word for word

    async def execute(self, args: dict[str, Any], ctx: ToolContext) -> str:
        if self.async_run is not None:
            return await self.async_run(args, ctx)
        if self.run is not None:
            return self.run(args, ctx)
        raise RuntimeError(f"tool {self.name} has no handler")

    def to_openai_schema(self) -> dict[str, Any]:
        """JSON schema shape for OpenAI tool-calling."""
        return {
            "type": "function",
            "function": {
                "name": self.name,
                "description": self.description,
                "parameters": self.parameters,
            },
        }

    def to_anthropic_schema(self) -> dict[str, Any]:
        """JSON schema shape for Anthropic tool use."""
        return {
            "name": self.name,
            "description": self.description,
            "input_schema": self.parameters,
        }
