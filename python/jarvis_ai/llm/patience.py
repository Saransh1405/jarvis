"""Wait and try again when a model says too many requests came at once."""

import asyncio
import logging
import re
from collections.abc import Awaitable, Callable
from typing import TypeVar

import anthropic
import openai

logger = logging.getLogger(__name__)

T = TypeVar("T")
TRIES = 4
LONGEST = 65.0  # seconds; per-minute limits are clear again by then
_WAIT = re.compile(r"retry in ([\d.]+)s", re.IGNORECASE)
_HOPELESS = ("insufficient_quota", "perday", "credit balance")  # waiting a minute won't help


async def patiently(call: Callable[[], Awaitable[T]], sleep: Callable[[float], Awaitable[None]] | None = None) -> T:
    for attempt in range(1, TRIES + 1):
        try:
            return await call()
        except (openai.RateLimitError, anthropic.RateLimitError) as exc:
            detail = f"{exc} {exc.body}"
            if attempt == TRIES or any(word in detail.lower() for word in _HOPELESS):
                raise
            told = _WAIT.search(detail)
            seconds = min(float(told.group(1)) + 1 if told else 15.0 * attempt, LONGEST)
            logger.info("model is busy, waiting %.0fs", seconds)
            await (sleep or asyncio.sleep)(seconds)
    raise AssertionError("unreachable")
