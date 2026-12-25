"""Where bots are kept, and what each one has spent."""

from __future__ import annotations

import json
from dataclasses import replace
from datetime import datetime, timezone
from decimal import Decimal
from typing import Any
from uuid import uuid4

import asyncpg

from jarvis_ai.bots.models import MAIN, Bot

FIELDS = frozenset({"name", "job", "color", "paused", "daily_limit_inr", "run_limit_inr"})
# scope -> (US dollars, calls whose price isn't known)
Spend = dict[str | None, tuple[Decimal, int]]


def _check(fields: dict[str, Any]) -> None:
    unknown = set(fields) - FIELDS
    if unknown:
        raise ValueError(f"unknown fields: {sorted(unknown)}")


class InMemoryBotsStore:
    def __init__(self) -> None:
        self._bots: dict[str, Bot] = {}
        self.spent: dict[tuple[str, str | None], tuple[Decimal, int]] = {}

    async def ensure_main(self, user_id: str) -> None:
        if await self.main(user_id) is None:
            await self._add(user_id, MAIN.name, is_main=True)

    async def create(
        self, user_id: str, name: str, job: str, color: str, daily_limit_inr: int | None, run_limit_inr: int = 10
    ) -> Bot:
        return await self._add(
            user_id, name, job=job, color=color, daily_limit_inr=daily_limit_inr, run_limit_inr=run_limit_inr
        )

    async def _add(self, user_id: str, name: str, **fields: Any) -> Bot:
        bot = Bot(id=str(uuid4()), user_id=user_id, name=name, created_at=datetime.now(timezone.utc), **fields)
        self._bots[bot.id] = bot
        return bot

    async def list(self, user_id: str) -> list[Bot]:
        rows = [b for b in self._bots.values() if b.user_id == user_id]
        return sorted(rows, key=lambda b: not b.is_main)

    async def main(self, user_id: str) -> Bot | None:
        return next((b for b in self._bots.values() if b.user_id == user_id and b.is_main), None)

    async def get(self, user_id: str, bot_id: str) -> Bot | None:
        bot = self._bots.get(bot_id)
        return bot if bot is not None and bot.user_id == user_id else None

    async def update(self, user_id: str, bot_id: str, **fields: Any) -> Bot | None:
        _check(fields)
        bot = await self.get(user_id, bot_id)
        if bot is not None:
            bot = self._bots[bot_id] = replace(bot, **fields)
        return bot

    async def add_rules(self, user_id: str, bot_id: str, rules: dict[str, str]) -> None:
        bot = await self.get(user_id, bot_id)
        if bot is not None:
            self._bots[bot_id] = replace(bot, rules={**bot.rules, **rules})

    async def delete(self, user_id: str, bot_id: str) -> None:
        if await self.get(user_id, bot_id) is not None:
            del self._bots[bot_id]

    async def spend(self, user_id: str, since: datetime) -> Spend:
        return {scope: total for (owner, scope), total in self.spent.items() if owner == user_id}


_COLUMNS = "id::text, user_id, name, job, color, is_main, paused, daily_limit_inr, run_limit_inr, created_at, rules"


def _bot(row: asyncpg.Record) -> Bot:
    fields = dict(row)
    if isinstance(fields["rules"], str):
        fields["rules"] = json.loads(fields["rules"])
    return Bot(**fields)


class BotsRepository:
    def __init__(self, pool: asyncpg.Pool) -> None:
        self._pool = pool

    async def ensure_main(self, user_id: str) -> None:
        await self._pool.execute(
            """
            INSERT INTO bots (user_id, name, color, is_main) VALUES ($1, $2, $3, TRUE)
            ON CONFLICT (user_id) WHERE is_main DO NOTHING
            """,
            user_id,
            MAIN.name,
            MAIN.color,
        )

    async def create(
        self, user_id: str, name: str, job: str, color: str, daily_limit_inr: int | None, run_limit_inr: int = 10
    ) -> Bot:
        row = await self._pool.fetchrow(
            f"""
            INSERT INTO bots (user_id, name, job, color, daily_limit_inr, run_limit_inr)
            VALUES ($1, $2, $3, $4, $5, $6)
            RETURNING {_COLUMNS}
            """,
            user_id,
            name,
            job,
            color,
            daily_limit_inr,
            run_limit_inr,
        )
        return _bot(row)

    async def list(self, user_id: str) -> list[Bot]:
        rows = await self._pool.fetch(
            f"SELECT {_COLUMNS} FROM bots WHERE user_id = $1 ORDER BY is_main DESC, created_at", user_id
        )
        return [_bot(row) for row in rows]

    async def main(self, user_id: str) -> Bot | None:
        row = await self._pool.fetchrow(f"SELECT {_COLUMNS} FROM bots WHERE user_id = $1 AND is_main", user_id)
        return _bot(row) if row is not None else None

    async def get(self, user_id: str, bot_id: str) -> Bot | None:
        try:
            row = await self._pool.fetchrow(
                f"SELECT {_COLUMNS} FROM bots WHERE user_id = $1 AND id = $2::uuid", user_id, bot_id
            )
        except asyncpg.DataError:  # not an id at all
            return None
        return _bot(row) if row is not None else None

    async def update(self, user_id: str, bot_id: str, **fields: Any) -> Bot | None:
        _check(fields)
        if not fields:
            return await self.get(user_id, bot_id)
        changes = ", ".join(f"{name} = ${i}" for i, name in enumerate(fields, start=3))
        try:
            row = await self._pool.fetchrow(
                f"""
                UPDATE bots SET {changes}, updated_at = NOW()
                WHERE user_id = $1 AND id = $2::uuid
                RETURNING {_COLUMNS}
                """,
                user_id,
                bot_id,
                *fields.values(),
            )
        except asyncpg.DataError:
            return None
        return _bot(row) if row is not None else None

    async def add_rules(self, user_id: str, bot_id: str, rules: dict[str, str]) -> None:
        await self._pool.execute(
            "UPDATE bots SET rules = rules || $3::jsonb, updated_at = NOW() WHERE user_id = $1 AND id = $2::uuid",
            user_id,
            bot_id,
            json.dumps(rules),
        )

    async def delete(self, user_id: str, bot_id: str) -> None:
        await self._pool.execute("DELETE FROM bots WHERE user_id = $1 AND id = $2::uuid", user_id, bot_id)

    async def spend(self, user_id: str, since: datetime) -> Spend:
        rows = await self._pool.fetch(
            """
            SELECT bot_id, COALESCE(SUM(cost_usd), 0) AS usd, COUNT(*) FILTER (WHERE cost_usd IS NULL) AS unpriced
            FROM llm_usage
            WHERE user_id = $1 AND created_at >= $2
            GROUP BY bot_id
            """,
            user_id,
            since,
        )
        return {row["bot_id"]: (row["usd"], row["unpriced"]) for row in rows}
