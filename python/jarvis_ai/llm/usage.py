"""Token usage types, vendor parsing, and the scope that says what a call was for."""

from collections.abc import Iterator
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass, replace
from decimal import Decimal
from typing import Any


@dataclass(frozen=True)
class TokenUsage:
    """Tokens for one call. input_tokens is the whole prompt, cached part included."""

    input_tokens: int = 0
    output_tokens: int = 0
    cached_tokens: int = 0
    cache_write_tokens: int = 0
    image_tokens: int = 0  # how many of output_tokens are a picture or a video


@dataclass(frozen=True)
class UsageScope:
    """Who and what a model call is for."""

    step_type: str = "unknown"
    user_id: str | None = None
    conversation_id: str | None = None
    task_id: str | None = None
    bot_id: str | None = None  # None = the main bot


_scope: ContextVar[UsageScope] = ContextVar("jarvis_usage_scope", default=UsageScope())


def current_scope() -> UsageScope:
    return _scope.get()


def bind_usage(**fields: str | None) -> None:
    """Fill in details learned part-way through the enclosing usage_scope."""
    _scope.set(replace(_scope.get(), **fields))


@contextmanager
def usage_scope(step_type: str, **fields: str | None) -> Iterator[None]:
    """Attribute model calls inside the block. Fields not given are inherited."""
    token = _scope.set(replace(_scope.get(), step_type=step_type, **fields))
    try:
        yield
    finally:
        _scope.reset(token)


@dataclass
class UsageTally:
    """Running total of the model calls made inside a usage_tally block."""

    calls: int = 0
    input_tokens: int = 0
    output_tokens: int = 0
    cached_tokens: int = 0
    cost_usd: Decimal | None = None
    unpriced_calls: int = 0

    @property
    def tokens(self) -> int:
        return self.input_tokens + self.output_tokens

    def add(self, usage: TokenUsage, cost: Decimal | None) -> None:
        self.calls += 1
        self.input_tokens += usage.input_tokens
        self.output_tokens += usage.output_tokens
        self.cached_tokens += usage.cached_tokens
        if cost is None:
            self.unpriced_calls += 1
        else:
            self.cost_usd = (self.cost_usd or Decimal(0)) + cost


_tally: ContextVar[UsageTally | None] = ContextVar("jarvis_usage_tally", default=None)


@contextmanager
def usage_tally() -> Iterator[UsageTally]:
    """Count tokens for the calls in this block, e.g. one task step."""
    tally = UsageTally()
    token = _tally.set(tally)
    try:
        yield tally
    finally:
        _tally.reset(token)


def spent_here() -> Decimal:
    """US dollars spent so far in the innermost usage_tally block."""
    tally = _tally.get()
    return (tally.cost_usd if tally is not None else None) or Decimal(0)


def add_to_tally(usage: TokenUsage, cost: Decimal | None) -> None:
    tally = _tally.get()
    if tally is not None:
        tally.add(usage, cost)


def _count(source: Any, name: str) -> int:
    return int(getattr(source, name, None) or 0)


def from_openai(usage: Any) -> TokenUsage | None:
    """Chat Completions and Embeddings usage, including OpenAI-compatible vendors."""
    if usage is None:
        return None
    prompt = _count(usage, "prompt_tokens")
    # Gemini's compatible endpoint can leave thinking tokens out of completion_tokens
    # while still counting them in total_tokens.
    output = max(_count(usage, "completion_tokens"), _count(usage, "total_tokens") - prompt)
    details = getattr(usage, "prompt_tokens_details", None)
    return TokenUsage(
        input_tokens=prompt,
        output_tokens=output,
        cached_tokens=_count(details, "cached_tokens"),
    )


def from_anthropic(usage: Any) -> TokenUsage | None:
    """Anthropic reports cache reads and writes outside input_tokens; fold them in."""
    if usage is None:
        return None
    cached = _count(usage, "cache_read_input_tokens")
    written = _count(usage, "cache_creation_input_tokens")
    return TokenUsage(
        input_tokens=_count(usage, "input_tokens") + cached + written,
        output_tokens=_count(usage, "output_tokens"),
        cached_tokens=cached,
        cache_write_tokens=written,
    )
