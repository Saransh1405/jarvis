"""The record of each report, and the comments on it."""

from __future__ import annotations

import json
from dataclasses import dataclass, field, replace
from datetime import datetime, timezone
from typing import Any
from uuid import uuid4

import asyncpg


@dataclass(frozen=True)
class Report:
    id: str
    user_id: str
    name: str
    created_at: datetime
    updated_at: datetime
    blocks: list[dict[str, Any]] = field(default_factory=list)
    bot_id: str | None = None
    how: str = ""
    skill_id: str | None = None
    task_id: str | None = None
    share_key: str | None = None
    version: int = 1


@dataclass(frozen=True)
class Comment:
    id: int
    text: str
    about: str
    done: bool
    created_at: datetime


def _now() -> datetime:
    return datetime.now(timezone.utc)


class InMemoryReports:
    def __init__(self) -> None:
        self.rows: dict[str, Report] = {}
        self._comments: dict[str, list[Comment]] = {}
        self._last = 0

    async def list(self, user_id: str) -> list[Report]:
        """Newest change first, without the blocks."""
        mine = [replace(r, blocks=[]) for r in self.rows.values() if r.user_id == user_id]
        return sorted(mine, key=lambda r: r.updated_at, reverse=True)

    async def get(self, user_id: str, report_id: str) -> Report | None:
        row = self.rows.get(report_id)
        return row if row is not None and row.user_id == user_id else None

    async def named(self, user_id: str, bot_id: str | None, name: str) -> Report | None:
        return next((r for r in self.rows.values() if (r.user_id, r.bot_id, r.name.lower()) == (user_id, bot_id, name.lower())), None)

    async def shared(self, key: str) -> Report | None:
        return next((r for r in self.rows.values() if r.share_key == key), None)

    async def for_tasks(self, user_id: str, task_ids: list[str]) -> list[Report]:
        return [r for r in await self.list(user_id) if r.task_id in task_ids]

    async def add(self, user_id: str, bot_id: str | None, name: str, **fields: Any) -> Report | None:
        """None when the bot already has one with that name."""
        if await self.named(user_id, bot_id, name) is not None:
            return None
        row = Report(id=str(uuid4()), user_id=user_id, bot_id=bot_id, name=name, created_at=_now(), updated_at=_now(), **fields)
        self.rows[row.id] = row
        return row

    async def write(self, old: Report, blocks: list[dict[str, Any]], how: str, skill_id: str | None, task_id: str | None) -> Report | None:
        """None when it was changed or deleted since old was read."""
        now = self.rows.get(old.id)
        if now is None or now.version != old.version:
            return None
        self.rows[old.id] = replace(now, blocks=blocks, how=how, skill_id=skill_id, task_id=task_id, version=now.version + 1, updated_at=_now())
        return self.rows[old.id]

    async def share(self, user_id: str, report_id: str, key: str | None) -> Report | None:
        """A link that is already on stays the same."""
        row = await self.get(user_id, report_id)
        if row is not None:
            row = self.rows[report_id] = replace(row, share_key=key and (row.share_key or key))
        return row

    async def delete(self, user_id: str, report_id: str) -> bool:
        if await self.get(user_id, report_id) is None:
            return False
        del self.rows[report_id]
        self._comments.pop(report_id, None)
        return True

    async def delete_for_bot(self, user_id: str, bot_id: str) -> None:
        for row in [r for r in self.rows.values() if (r.user_id, r.bot_id) == (user_id, bot_id)]:
            await self.delete(user_id, row.id)

    async def comments(self, report_id: str) -> list[Comment]:
        """Oldest first."""
        return list(self._comments.get(report_id, []))

    async def comment(self, report_id: str, text: str, about: str) -> Comment:
        self._last += 1
        new = Comment(self._last, text, about, False, _now())
        self._comments.setdefault(report_id, []).append(new)
        return new

    async def done(self, report_id: str, ids: list[int]) -> None:
        self._comments[report_id] = [replace(c, done=c.done or c.id in ids) for c in await self.comments(report_id)]

    async def uncomment(self, report_id: str, comment_id: int) -> None:
        self._comments[report_id] = [c for c in await self.comments(report_id) if c.id != comment_id]


_HEAD = "id::text, user_id, bot_id, name, how, skill_id, task_id, share_key, version, created_at, updated_at"
_ALL = f"{_HEAD}, blocks"


def _row(row: asyncpg.Record | None) -> Report | None:
    if row is None:
        return None
    fields = dict(row)
    if isinstance(fields.get("blocks"), str):
        fields["blocks"] = json.loads(fields["blocks"])
    return Report(**fields)


class ReportsRepository:
    def __init__(self, pool: asyncpg.Pool) -> None:
        self._pool = pool

    async def list(self, user_id: str) -> list[Report]:
        """Newest change first, without the blocks."""
        rows = await self._pool.fetch(f"SELECT {_HEAD} FROM reports WHERE user_id = $1 ORDER BY updated_at DESC", user_id)
        return [Report(**dict(r)) for r in rows]

    async def get(self, user_id: str, report_id: str) -> Report | None:
        return _row(await self._pool.fetchrow(f"SELECT {_ALL} FROM reports WHERE id::text = $1 AND user_id = $2", report_id, user_id))

    async def named(self, user_id: str, bot_id: str | None, name: str) -> Report | None:
        return _row(await self._pool.fetchrow(
            f"SELECT {_ALL} FROM reports WHERE user_id = $1 AND COALESCE(bot_id, '') = COALESCE($2, '') AND LOWER(name) = LOWER($3)", user_id, bot_id, name
        ))

    async def shared(self, key: str) -> Report | None:
        return _row(await self._pool.fetchrow(f"SELECT {_ALL} FROM reports WHERE share_key = $1", key))

    async def for_tasks(self, user_id: str, task_ids: list[str]) -> list[Report]:
        rows = await self._pool.fetch(
            f"SELECT {_HEAD} FROM reports WHERE user_id = $1 AND task_id = ANY($2::text[]) ORDER BY updated_at DESC", user_id, task_ids
        )
        return [Report(**dict(r)) for r in rows]

    async def add(
        self, user_id: str, bot_id: str | None, name: str, *, blocks: list[dict[str, Any]], how: str = "", skill_id: str | None = None, task_id: str | None = None
    ) -> Report | None:
        """None when the bot already has one with that name."""
        return _row(await self._pool.fetchrow(
            f"""
            INSERT INTO reports (user_id, bot_id, name, blocks, how, skill_id, task_id) VALUES ($1, $2, $3, $4::jsonb, $5, $6, $7)
            ON CONFLICT DO NOTHING RETURNING {_ALL}
            """,
            user_id, bot_id, name, json.dumps(blocks), how, skill_id, task_id,
        ))

    async def write(self, old: Report, blocks: list[dict[str, Any]], how: str, skill_id: str | None, task_id: str | None) -> Report | None:
        """None when it was changed or deleted since old was read."""
        return _row(await self._pool.fetchrow(
            f"""
            UPDATE reports SET blocks = $3::jsonb, how = $4, skill_id = $5, task_id = $6, version = version + 1, updated_at = NOW()
            WHERE id = $1::uuid AND version = $2 RETURNING {_ALL}
            """,
            old.id, old.version, json.dumps(blocks), how, skill_id, task_id,
        ))

    async def share(self, user_id: str, report_id: str, key: str | None) -> Report | None:
        """A link that is already on stays the same."""
        return _row(await self._pool.fetchrow(
            f"""
            UPDATE reports SET share_key = CASE WHEN $3::text IS NULL THEN NULL ELSE COALESCE(share_key, $3) END
            WHERE id::text = $1 AND user_id = $2 RETURNING {_ALL}
            """,
            report_id, user_id, key,
        ))

    async def delete(self, user_id: str, report_id: str) -> bool:
        return (await self._pool.execute("DELETE FROM reports WHERE id::text = $1 AND user_id = $2", report_id, user_id)).endswith(" 1")

    async def delete_for_bot(self, user_id: str, bot_id: str) -> None:
        await self._pool.execute("DELETE FROM reports WHERE user_id = $1 AND bot_id = $2", user_id, bot_id)

    async def comments(self, report_id: str) -> list[Comment]:
        """Oldest first."""
        rows = await self._pool.fetch("SELECT id, text, about, done, created_at FROM report_comments WHERE report_id = $1::uuid ORDER BY id", report_id)
        return [Comment(**dict(r)) for r in rows]

    async def comment(self, report_id: str, text: str, about: str) -> Comment:
        row = await self._pool.fetchrow(
            "INSERT INTO report_comments (report_id, text, about) VALUES ($1::uuid, $2, $3) RETURNING id, text, about, done, created_at", report_id, text, about
        )
        return Comment(**dict(row))

    async def done(self, report_id: str, ids: list[int]) -> None:
        await self._pool.execute("UPDATE report_comments SET done = TRUE WHERE report_id = $1::uuid AND id = ANY($2::bigint[])", report_id, ids)

    async def uncomment(self, report_id: str, comment_id: int) -> None:
        await self._pool.execute("DELETE FROM report_comments WHERE report_id = $1::uuid AND id = $2", report_id, comment_id)


def reports_store(pool: asyncpg.Pool | None):
    return ReportsRepository(pool) if pool is not None else InMemoryReports()
