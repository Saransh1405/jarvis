"""What Jarvis offers to do by itself: help with something it noticed, or a routine for what the user keeps asking."""

from __future__ import annotations

import json
from dataclasses import dataclass, replace
from datetime import datetime, timedelta, timezone
from uuid import uuid4

import asyncpg

ROUTINE = "routine"
SHOWN = {ROUTINE: timedelta(days=30)}  # how long a card stays; other topics:
SHOWN_USUALLY = timedelta(days=3)
MUTED = timedelta(days=30)  # after "less of this"
KEPT = timedelta(days=180)


@dataclass(frozen=True)
class Suggestion:
    id: str
    user_id: str
    topic: str  # email, calendar, tasks or routine
    key: str
    title: str
    text: str
    request: str
    created_at: datetime
    bot_id: str | None = None
    about: str = ""
    days: list[int] | None = None
    at_time: str | None = None
    status: str = "open"  # accepted, dismissed, or less = dismissed with "less of this"
    decided_at: datetime | None = None

    def shown(self, now: datetime) -> bool:
        return self.status == "open" and now - self.created_at < SHOWN.get(self.topic, SHOWN_USUALLY)


def muted(rows: list[Suggestion], now: datetime) -> set[str]:
    """The topics the user wants less of."""
    return {s.topic for s in rows if s.status == "less" and s.decided_at is not None and now - s.decided_at < MUTED}


def _now() -> datetime:
    return datetime.now(timezone.utc)


class InMemorySuggestions:
    def __init__(self) -> None:
        self.rows: dict[str, Suggestion] = {}
        self.active: list[str] = []  # for tests: who used Jarvis lately

    async def add(self, user_id: str, **fields) -> Suggestion | None:
        """None when this was offered before."""
        if any(s.user_id == user_id and s.key == fields["key"] for s in self.rows.values()):
            return None
        row = Suggestion(id=str(uuid4()), user_id=user_id, created_at=fields.pop("created_at", None) or _now(), **fields)
        self.rows[row.id] = row
        return row

    async def recent(self, user_id: str) -> list[Suggestion]:
        """Newest first, the decided ones too."""
        return sorted((s for s in self.rows.values() if s.user_id == user_id), key=lambda s: s.created_at, reverse=True)

    async def get(self, user_id: str, suggestion_id: str) -> Suggestion | None:
        row = self.rows.get(suggestion_id)
        return row if row is not None and row.user_id == user_id else None

    async def move(self, row: Suggestion, was: str, to: str) -> bool:
        """False when it was decided in the meantime."""
        if self.rows[row.id].status != was:
            return False
        self.rows[row.id] = replace(self.rows[row.id], status=to, decided_at=None if to == "open" else _now())
        return True

    async def active_users(self, since: datetime) -> list[str]:
        return self.active


_COLUMNS = "id::text, user_id, bot_id, topic, key, title, text, request, about, days, at_time, status, created_at, decided_at"


def _row(row: asyncpg.Record) -> Suggestion:
    fields = dict(row)
    if isinstance(fields["days"], str):
        fields["days"] = json.loads(fields["days"])
    return Suggestion(**fields)


class SuggestionsRepository:
    def __init__(self, pool: asyncpg.Pool) -> None:
        self._pool = pool

    async def add(self, user_id: str, *, topic, key, title, text, request, about="", bot_id=None, days=None, at_time=None, created_at=None) -> Suggestion | None:
        """None when this was offered before."""
        row = await self._pool.fetchrow(
            f"""
            INSERT INTO suggestions (user_id, bot_id, topic, key, title, text, request, about, days, at_time, created_at)
            VALUES ($1, $2, $3, $4, $5, $6, $7, $8, $9::jsonb, $10, COALESCE($11, NOW()))
            ON CONFLICT (user_id, key) DO NOTHING RETURNING {_COLUMNS}
            """,
            user_id, bot_id, topic, key, title, text, request, about, None if days is None else json.dumps(days), at_time, created_at,
        )
        return _row(row) if row is not None else None

    async def recent(self, user_id: str) -> list[Suggestion]:
        """Newest first, the decided ones too."""
        rows = await self._pool.fetch(
            f"SELECT {_COLUMNS} FROM suggestions WHERE user_id = $1 AND created_at > $2 ORDER BY created_at DESC", user_id, _now() - KEPT
        )
        return [_row(r) for r in rows]

    async def get(self, user_id: str, suggestion_id: str) -> Suggestion | None:
        row = await self._pool.fetchrow(f"SELECT {_COLUMNS} FROM suggestions WHERE id::text = $1 AND user_id = $2", suggestion_id, user_id)
        return _row(row) if row is not None else None

    async def move(self, row: Suggestion, was: str, to: str) -> bool:
        """False when it was decided in the meantime."""
        result = await self._pool.execute(
            "UPDATE suggestions SET status = $3, decided_at = CASE WHEN $3 = 'open' THEN NULL ELSE NOW() END WHERE id = $1::uuid AND status = $2",
            row.id, was, to,
        )
        return result.endswith(" 1")

    async def active_users(self, since: datetime) -> list[str]:
        """Who used Jarvis themselves lately. Nobody else is worth a model call every day."""
        rows = await self._pool.fetch(
            """
            SELECT user_id::text AS id FROM tasks WHERE source = 'user' AND created_at > $1
            UNION SELECT user_id::text FROM conversations WHERE updated_at > $1 AND user_id IS NOT NULL
            """,
            since,
        )
        return [r["id"] for r in rows]


def suggestions_store(pool: asyncpg.Pool | None):
    return SuggestionsRepository(pool) if pool is not None else InMemorySuggestions()
