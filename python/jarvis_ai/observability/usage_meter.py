"""Record tokens and cost for every billed model call."""

import logging
from dataclasses import dataclass
from decimal import Decimal
from typing import Protocol

import asyncpg

from jarvis_ai.llm.pricing import cost_usd
from jarvis_ai.llm.usage import TokenUsage, UsageScope, add_to_tally, current_scope

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class UsageEvent:
    scope: UsageScope
    operation: str
    provider: str
    model: str
    usage: TokenUsage
    cost_usd: Decimal | None


class UsageMeter(Protocol):
    async def record(self, event: UsageEvent) -> None: ...


async def record_usage(
    meter: UsageMeter | None,
    *,
    operation: str,
    provider: str,
    model: str,
    usage: TokenUsage | None,
) -> None:
    """Log the call and store it. Metering problems never fail the user's request."""
    if usage is None:
        logger.warning("llm_usage missing provider=%s model=%s op=%s", provider, model, operation)
        return
    scope = current_scope()
    event = UsageEvent(scope, operation, provider, model, usage, cost_usd(model, usage))
    add_to_tally(usage, event.cost_usd)
    logger.info(
        "llm_usage user_id=%s step=%s op=%s model=%s input=%s cached=%s output=%s cost_usd=%s",
        scope.user_id or "-",
        scope.step_type,
        operation,
        model,
        usage.input_tokens,
        usage.cached_tokens,
        usage.output_tokens,
        "unknown" if event.cost_usd is None else f"{event.cost_usd:.8f}",
    )
    if meter is None:
        return
    try:
        await meter.record(event)
    except Exception:
        logger.exception("llm_usage write failed")


class PostgresUsageMeter:
    def __init__(self, pool: asyncpg.Pool) -> None:
        self._pool = pool

    async def record(self, event: UsageEvent) -> None:
        await self._pool.execute(
            """
            INSERT INTO llm_usage (
                user_id, conversation_id, task_id, step_type, operation, provider, model,
                input_tokens, cached_tokens, cache_write_tokens, output_tokens, cost_usd, bot_id
            )
            VALUES ($1, $2, $3, $4, $5, $6, $7, $8, $9, $10, $11, $12, $13)
            """,
            event.scope.user_id,
            event.scope.conversation_id,
            event.scope.task_id,
            event.scope.step_type,
            event.operation,
            event.provider,
            event.model,
            event.usage.input_tokens,
            event.usage.cached_tokens,
            event.usage.cache_write_tokens,
            event.usage.output_tokens,
            event.cost_usd,
            event.scope.bot_id,
        )


class InMemoryUsageMeter:
    """Keeps events for unit tests and the benchmark runner."""

    def __init__(self) -> None:
        self.events: list[UsageEvent] = []

    async def record(self, event: UsageEvent) -> None:
        self.events.append(event)
