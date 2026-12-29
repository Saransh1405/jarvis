"""Wait and try again when a model is busy: too many requests at once, or trouble on the provider's side."""

import asyncio
import logging
import re
from collections.abc import Awaitable, Callable, Iterator
from typing import TypeVar

import anthropic
import openai

logger = logging.getLogger(__name__)

T = TypeVar("T")
WAITS = (15.0, 30.0, 45.0)  # seconds before each new try
LONGEST = 65.0  # per-minute limits are clear again by then
CHAT_WAITS = (3.0, 8.0, 15.0)  # for all of one answer, since someone is watching
CHAT_LONGEST = 20.0
_WAIT = re.compile(r"retry in ([\d.]+)s", re.IGNORECASE)
_HOPELESS = ("insufficient_quota", "perday", "credit balance")  # waiting a minute won't help


def is_busy(exc: Exception) -> bool:
    """Whether the same request may well work in a moment."""
    if isinstance(exc, (openai.APITimeoutError, anthropic.APITimeoutError)):
        return False  # it already waited for minutes
    if isinstance(exc, (openai.APIConnectionError, anthropic.APIConnectionError)):
        return True
    if not isinstance(exc, (openai.APIStatusError, anthropic.APIStatusError)):
        return False
    if exc.status_code == 429:
        return not any(word in f"{exc} {exc.body}".lower() for word in _HOPELESS)
    return exc.status_code >= 500


async def patiently(
    call: Callable[[], Awaitable[T]],
    sleep: Callable[[float], Awaitable[None]] | None = None,
    chat_waits: Iterator[float] | None = None,
) -> T:
    """chat_waits = iter(CHAT_WAITS), shared by every call of one answer, so a chat never hangs for long."""
    waits = iter(WAITS) if chat_waits is None else chat_waits
    while True:
        try:
            return await call()
        except Exception as exc:
            if not is_busy(exc):
                raise
            told = _WAIT.search(f"{exc} {getattr(exc, 'body', '')}")
            if told and chat_waits is not None and float(told.group(1)) > CHAT_LONGEST:
                raise
            planned = next(waits, None)
            if planned is None:
                raise
            seconds = min(float(told.group(1)) + 1 if told else planned, LONGEST)
            logger.info("model is busy (%s), waiting %.0fs", type(exc).__name__, seconds)
        await (sleep or asyncio.sleep)(seconds)
