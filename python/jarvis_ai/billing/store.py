"""Daily usage counts and subscriptions."""

from dataclasses import dataclass, field, replace
from datetime import date, datetime, timezone

import asyncpg


@dataclass(frozen=True)
class Subscription:
    id: str
    user_id: str
    plan: str
    status: str
    current_end: datetime | None = None
    cancel_at_end: bool = False
    created_at: datetime = field(default_factory=lambda: datetime.now(timezone.utc))


class InMemoryBillingStore:
    def __init__(self) -> None:
        self.usage: dict[tuple[str, date, str], int] = {}
        self.subs: dict[str, Subscription] = {}

    async def take(self, user_id: str, day: date, kind: str, limit: int, amount: int = 1) -> bool:
        used = self.usage.get((user_id, day, kind), 0)
        if used + amount > limit:
            return False
        self.usage[(user_id, day, kind)] = used + amount
        return True

    async def give_back(self, user_id: str, day: date, kind: str, amount: int = 1) -> None:
        key = (user_id, day, kind)
        self.usage[key] = max(self.usage.get(key, 0) - amount, 0)

    async def used(self, user_id: str, day: date) -> dict[str, int]:
        return {k: n for (u, d, k), n in self.usage.items() if (u, d) == (user_id, day)}

    async def list(self, user_id: str) -> list[Subscription]:
        return sorted((s for s in self.subs.values() if s.user_id == user_id), key=lambda s: s.created_at, reverse=True)

    async def get(self, sub_id: str) -> Subscription | None:
        return self.subs.get(sub_id)

    async def save(self, sub: Subscription) -> None:
        old = self.subs.get(sub.id)
        self.subs[sub.id] = replace(sub, created_at=old.created_at) if old else sub


class BillingRepository:
    def __init__(self, pool: asyncpg.Pool) -> None:
        self._pool = pool

    async def take(self, user_id: str, day: date, kind: str, limit: int, amount: int = 1) -> bool:
        """Count a use. False, counting nothing, when it would go over the limit."""
        if amount > limit:
            return False
        row = await self._pool.fetchrow(
            """
            INSERT INTO plan_usage (user_id, day, kind, used) VALUES ($1, $2, $3, $5)
            ON CONFLICT (user_id, day, kind) DO UPDATE SET used = plan_usage.used + $5
            WHERE plan_usage.used + $5 <= $4
            RETURNING used
            """,
            user_id,
            day,
            kind,
            limit,
            amount,
        )
        return row is not None

    async def give_back(self, user_id: str, day: date, kind: str, amount: int = 1) -> None:
        await self._pool.execute(
            "UPDATE plan_usage SET used = GREATEST(used - $4, 0) WHERE user_id = $1 AND day = $2 AND kind = $3",
            user_id,
            day,
            kind,
            amount,
        )

    async def used(self, user_id: str, day: date) -> dict[str, int]:
        rows = await self._pool.fetch(
            "SELECT kind, used FROM plan_usage WHERE user_id = $1 AND day = $2", user_id, day
        )
        return {row["kind"]: row["used"] for row in rows}

    async def list(self, user_id: str) -> list[Subscription]:
        rows = await self._pool.fetch(
            f"SELECT {_COLUMNS} FROM subscriptions WHERE user_id = $1 ORDER BY created_at DESC", user_id
        )
        return [Subscription(**dict(row)) for row in rows]

    async def get(self, sub_id: str) -> Subscription | None:
        row = await self._pool.fetchrow(f"SELECT {_COLUMNS} FROM subscriptions WHERE id = $1", sub_id)
        return Subscription(**dict(row)) if row else None

    async def save(self, sub: Subscription) -> None:
        await self._pool.execute(
            """
            INSERT INTO subscriptions (id, user_id, plan, status, current_end, cancel_at_end, created_at)
            VALUES ($1, $2, $3, $4, $5, $6, $7)
            ON CONFLICT (id) DO UPDATE SET
                plan = EXCLUDED.plan,
                status = EXCLUDED.status,
                current_end = EXCLUDED.current_end,
                cancel_at_end = EXCLUDED.cancel_at_end,
                updated_at = NOW()
            """,
            sub.id,
            sub.user_id,
            sub.plan,
            sub.status,
            sub.current_end,
            sub.cancel_at_end,
            sub.created_at,
        )


_COLUMNS = "id, user_id, plan, status, current_end, cancel_at_end, created_at"
