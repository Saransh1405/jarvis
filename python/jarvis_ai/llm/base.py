"""LLM provider interface — all vendors implement this contract."""

from abc import ABC, abstractmethod
from collections.abc import AsyncIterator
from typing import Any

from jarvis_ai.llm.agent_types import AgentTurn
from jarvis_ai.llm.usage import TokenUsage
from jarvis_ai.observability.usage_meter import UsageMeter, record_usage

DEFAULT_SYSTEM_PROMPT = (
    "You are JARVIS, a helpful personal AI assistant. "
    "Be concise, accurate, and conversational. "
    "Use tools when they help answer accurately. "
    "When a message asks for several things, check before you answer that you covered every one. "
    "If you leave one out or could not do it, name it and say why. "
    "For arithmetic (including 'what is X times Y'), always use the calculator tool—do not mental math."
    "When the user asks to save a note, use save_note. "
    "When they ask to be reminded at a specific date or time, use set_reminder with "
    "message and due_at as the date and time on the user's own clock, with no offset, "
    "such as 2026-09-22T15:30:00. Count days from now_local in the user context block. "
    "If they want it to repeat, set recurrence to exactly one of daily, weekdays, "
    "weekly, or monthly. For any other repeat pattern, ask which of those four they want. "
    "When something needs the user's yes, the app asks them itself, so call the tool at once and never ask for approval in words. "
    "Say that something was saved, set or sent only when the tool's result says so, and then say it is done. "
    "Do not use remember_fact for timed reminders; use set_reminder instead."
)


class ModelKeyError(Exception):
    """A problem with a user's own model key, worded so it can be shown to them."""


class LLMProvider(ABC):
    """Vendor-agnostic LLM boundary used by the orchestrator."""

    # Where token usage is stored. None still logs each call.
    meter: UsageMeter | None = None
    # True when this runs on the user's own API key.
    user_key: bool = False
    # Whether it opens PDFs itself. Otherwise it is sent their text.
    reads_pdfs: bool = False

    async def _record_usage(self, operation: str, usage: TokenUsage | None) -> None:
        """Every vendor implementation calls this after a billed request."""
        await record_usage(
            self.meter,
            operation=operation,
            provider=self.name,
            model=self.model,
            usage=usage,
        )

    @property
    @abstractmethod
    def name(self) -> str:
        """Provider identifier (stub, openai, anthropic)."""

    @property
    @abstractmethod
    def model(self) -> str:
        """Active model name for this provider instance."""

    async def list_models(self) -> list[str]:
        """Model names this key can use."""
        return [self.model]

    @abstractmethod
    async def complete(self, message: str, system: str | None = None) -> str:
        """Return the full model response for a single user message."""

    @abstractmethod
    async def stream(self, message: str, system: str | None = None) -> AsyncIterator[str]:
        """Yield incremental text deltas as the model generates them."""

    @abstractmethod
    async def agent_turn(
        self,
        messages: list[dict[str, Any]],
        tools: list[dict[str, Any]],
    ) -> AgentTurn:
        """One turn of the tool-calling agent loop."""
