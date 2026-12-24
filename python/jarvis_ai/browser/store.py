"""Which browsers are open, and how long each user's have run."""

from dataclasses import dataclass, replace
from datetime import datetime
from uuid import uuid4

import asyncpg


@dataclass(frozen=True)
class BrowserSession:
    id: str
    user_id: str
    task_id: str
    started_at: datetime
    ends_by: datetime
    remote_id: str | None = None
    idle_by: datetime | None = None
    ended_at: datetime | None = None

    def last_moment(self) -> datetime:
        """It can't have run past this, even if nobody recorded the end."""
        return min(t for t in (self.ends_by, self.idle_by, self.ended_at) if t is not None)


class InMemoryBrowserStore:
    def __init__(self) -> None:
        self.rows: dict[str, BrowserSession] = {}

    async def reserve(self, user_id: str, task_id: str, now: datetime, ends_by: datetime) -> BrowserSession | None:
        for row in self.rows.values():
            if row.user_id == user_id and row.ended_at is None:
                if row.last_moment() > now:
                    return None
                self.rows[row.id] = replace(row, ended_at=row.last_moment())
        row = BrowserSession(str(uuid4()), user_id, task_id, now, ends_by)
        self.rows[row.id] = row
        return row

    async def attach(self, row_id: str, remote_id: str) -> None:
        self.rows[row_id] = replace(self.rows[row_id], remote_id=remote_id)

    async def discard(self, row_id: str) -> None:
        self.rows.pop(row_id, None)

    async def for_task(self, task_id: str, now: datetime) -> BrowserSession | None:
        return next(
            (r for r in self.rows.values() if r.task_id == task_id and r.ended_at is None and r.last_moment() > now),
            None,
        )

    async def set_idle(self, row_id: str, idle_by: datetime | None) -> None:
        self.rows[row_id] = replace(self.rows[row_id], idle_by=idle_by)

    async def end(self, row_id: str, at: datetime) -> None:
        row = self.rows[row_id]
        if row.ended_at is None:
            self.rows[row_id] = replace(row, ended_at=min(at, row.last_moment()))

    async def seconds(self, user_id: str, since: datetime, now: datetime) -> int:
        spans = (
            (min(r.last_moment(), now) - r.started_at).total_seconds()
            for r in self.rows.values()
            if r.user_id == user_id and r.started_at >= since
        )
        return int(sum(max(s, 0) for s in spans))


_COLUMNS = "id::text, user_id, task_id, started_at, ends_by, remote_id, idle_by, ended_at"
_LAST = "LEAST(ends_by, idle_by, ended_at)"  # LEAST ignores NULLs


class BrowserRepository:
    def __init__(self, pool: asyncpg.Pool) -> None:
        self._pool = pool

    async def reserve(self, user_id: str, task_id: str, now: datetime, ends_by: datetime) -> BrowserSession | None:
        """None when the user already has a browser open."""
        await self._pool.execute(
            f"UPDATE browser_sessions SET ended_at = {_LAST} WHERE user_id = $1 AND ended_at IS NULL AND {_LAST} <= $2",
            user_id,
            now,
        )
        row = await self._pool.fetchrow(
            f"""
            INSERT INTO browser_sessions (user_id, task_id, started_at, ends_by) VALUES ($1, $2, $3, $4)
            ON CONFLICT (user_id) WHERE ended_at IS NULL DO NOTHING
            RETURNING {_COLUMNS}
            """,
            user_id,
            task_id,
            now,
            ends_by,
        )
        return BrowserSession(**dict(row)) if row else None

    async def attach(self, row_id: str, remote_id: str) -> None:
        await self._pool.execute("UPDATE browser_sessions SET remote_id = $2 WHERE id = $1::uuid", row_id, remote_id)

    async def discard(self, row_id: str) -> None:
        await self._pool.execute("DELETE FROM browser_sessions WHERE id = $1::uuid", row_id)

    async def for_task(self, task_id: str, now: datetime) -> BrowserSession | None:
        row = await self._pool.fetchrow(
            f"SELECT {_COLUMNS} FROM browser_sessions WHERE task_id = $1 AND ended_at IS NULL AND {_LAST} > $2",
            task_id,
            now,
        )
        return BrowserSession(**dict(row)) if row else None

    async def set_idle(self, row_id: str, idle_by: datetime | None) -> None:
        await self._pool.execute("UPDATE browser_sessions SET idle_by = $2 WHERE id = $1::uuid", row_id, idle_by)

    async def end(self, row_id: str, at: datetime) -> None:
        await self._pool.execute(
            "UPDATE browser_sessions SET ended_at = LEAST($2, ends_by, idle_by) WHERE id = $1::uuid AND ended_at IS NULL",
            row_id,
            at,
        )

    async def seconds(self, user_id: str, since: datetime, now: datetime) -> int:
        value = await self._pool.fetchval(
            """
            SELECT COALESCE(SUM(GREATEST(EXTRACT(EPOCH FROM LEAST(ends_by, idle_by, ended_at, $3) - started_at), 0)), 0)
            FROM browser_sessions WHERE user_id = $1 AND started_at >= $2
            """,
            user_id,
            since,
            now,
        )
        return int(value)
