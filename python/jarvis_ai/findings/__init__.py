"""What a bot has found and told the user: one short fact each, kept between its tasks."""

from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import datetime, timezone
from uuid import uuid4

import asyncpg

KEEP = 500  # per bot; the oldest go first
_WORD = re.compile(r"\w{4,}")


@dataclass(frozen=True)
class Finding:
    id: str
    user_id: str
    bot_id: str | None
    task_id: str
    skill_id: str | None
    text: str
    url: str
    created_at: datetime


def about(findings: list[Finding], query: str, limit: int) -> list[Finding]:
    """The ones sharing most words with the query, newest first among equals."""
    wanted = set(_WORD.findall(query.lower()))
    scored = [(len(wanted & set(_WORD.findall(f"{f.text} {f.url}".lower()))), f) for f in findings]
    scored = [pair for pair in scored if pair[0]]
    return [f for _, f in sorted(scored, key=lambda pair: (pair[0], pair[1].created_at), reverse=True)[:limit]]


class InMemoryFindings:
    def __init__(self) -> None:
        self._rows: list[Finding] = []

    async def save(self, task, rows: list[tuple[str, str]]) -> None:
        """Replaces what this task saved before, so doing it twice changes nothing."""
        now = datetime.now(timezone.utc)
        self._rows = [f for f in self._rows if f.task_id != task.id]
        self._rows += [
            Finding(str(uuid4()), task.user_id, task.bot_id, task.id, task.skill_id, text, url, now) for text, url in rows
        ]
        for old in (await self.recent(task.user_id, task.bot_id, limit=len(self._rows)))[KEEP:]:
            self._rows.remove(old)

    async def recent(self, user_id: str, bot_id: str | None, *, skill_id: str | None = None, limit: int = KEEP) -> list[Finding]:
        rows = [
            f for f in self._rows
            if f.user_id == user_id and f.bot_id == bot_id and (skill_id is None or f.skill_id == skill_id)
        ]
        return sorted(rows, key=lambda f: f.created_at, reverse=True)[:limit]

    async def delete(self, user_id: str, finding_id: str) -> None:
        self._rows = [f for f in self._rows if (f.user_id, f.id) != (user_id, finding_id)]

    async def delete_all(self, user_id: str, bot_id: str | None) -> None:
        self._rows = [f for f in self._rows if (f.user_id, f.bot_id) != (user_id, bot_id)]


_COLUMNS = "id::text, user_id, bot_id, task_id, skill_id, text, url, created_at"


class FindingsRepository:
    def __init__(self, pool: asyncpg.Pool) -> None:
        self._pool = pool

    async def save(self, task, rows: list[tuple[str, str]]) -> None:
        async with self._pool.acquire() as conn, conn.transaction():
            await conn.execute("DELETE FROM findings WHERE task_id = $1 AND user_id = $2", task.id, task.user_id)
            await conn.executemany(
                "INSERT INTO findings (user_id, bot_id, task_id, skill_id, text, url) VALUES ($1, $2, $3, $4, $5, $6)",
                [(task.user_id, task.bot_id, task.id, task.skill_id, text, url) for text, url in rows],
            )
            await conn.execute(
                """
                DELETE FROM findings WHERE id IN (
                    SELECT id FROM findings WHERE user_id = $1 AND bot_id IS NOT DISTINCT FROM $2
                    ORDER BY created_at DESC, id OFFSET $3
                )
                """,
                task.user_id,
                task.bot_id,
                KEEP,
            )

    async def recent(self, user_id: str, bot_id: str | None, *, skill_id: str | None = None, limit: int = KEEP) -> list[Finding]:
        rows = await self._pool.fetch(
            f"""
            SELECT {_COLUMNS} FROM findings
            WHERE user_id = $1 AND bot_id IS NOT DISTINCT FROM $2 AND ($3::text IS NULL OR skill_id = $3)
            ORDER BY created_at DESC, id LIMIT $4
            """,
            user_id,
            bot_id,
            skill_id,
            limit,
        )
        return [Finding(**row) for row in rows]

    async def delete(self, user_id: str, finding_id: str) -> None:
        try:
            await self._pool.execute("DELETE FROM findings WHERE user_id = $1 AND id = $2::uuid", user_id, finding_id)
        except asyncpg.DataError:
            pass  # not an id at all, so there is nothing to delete

    async def delete_all(self, user_id: str, bot_id: str | None) -> None:
        await self._pool.execute(
            "DELETE FROM findings WHERE user_id = $1 AND bot_id IS NOT DISTINCT FROM $2", user_id, bot_id
        )


def findings_store(pool=None) -> InMemoryFindings | FindingsRepository:
    return FindingsRepository(pool) if pool is not None else InMemoryFindings()
