"""Types for the LLM agent / tool-calling loop."""

from dataclasses import dataclass, field
from typing import Any


@dataclass(frozen=True)
class ToolCall:
    """One tool the LLM wants to invoke."""

    id: str
    name: str
    arguments: dict[str, Any]
    cut_off: bool = False  # the answer ended in the middle of it, so it must not run


CUT_OFF = "Error: that was too long, and it was cut off before the end. Nothing was done. Do it again, shorter or in several parts."


@dataclass
class AgentTurn:
    """One LLM response turn — either text, tool calls, or both."""

    text: str | None = None
    tool_calls: list[ToolCall] = field(default_factory=list)
    # Vendor-specific tool_call objects (e.g. Gemini thought_signature on extra_content)
    tool_call_payloads: list[dict[str, Any]] = field(default_factory=list)

    @property
    def wants_tools(self) -> bool:
        return len(self.tool_calls) > 0
