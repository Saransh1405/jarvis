"""The record of each file. Contents are in storage.py."""

import asyncio
import json
from dataclasses import dataclass, replace
from datetime import datetime, timedelta, timezone
from typing import Any
from uuid import uuid4

import asyncpg

UPLOAD_TIME = timedelta(hours=1)  # longer than an upload link works, so nothing arrives after its record is gone
UNUSED_TIME = timedelta(hours=24)  # attached in the message box and never sent


@dataclass(frozen=True)
class Made:
    """What to keep about a file Jarvis makes. content = what it was made from."""

    content: dict[str, Any]
    bot_id: str | None = None
    conversation_id: str | None = None
    task_id: str | None = None


@dataclass(frozen=True)
class File:
    id: str
    user_id: str
    name: str
    mime: str
    size: int
    pages: int
    source: str
    status: str
    created_at: datetime
    bot_id: str | None = None
    conversation_id: str | None = None
    task_id: str | None = None
    version: int = 1

    @property
    def ref(self) -> dict:
        """What a message keeps about it."""
        return {"id": self.id, "name": self.name, "mime": self.mime, "pages": self.pages}


def _now() -> datetime:
    return datetime.now(timezone.utc)


class InMemoryFiles:
    def __init__(self) -> None:
        self.rows: dict[str, File] = {}
        self._content: dict[str, dict[str, Any]] = {}
        self._lock = asyncio.Lock()

    async def add(self, user_id: str, name: str, mime: str, size: int, source: str, space: int | None, made: Made | None = None) -> File | None:
        """Hold a place for it. None when it doesn't fit in the user's space (in bytes; None = no limit)."""
        async with self._lock:
            if space is not None and await self.used(user_id) + size > space:
                return None
            row = File(str(uuid4()), user_id, name, mime, size, 1, source, "waiting", _now())
            if made is not None:
                before = [f.version for f in self.rows.values() if (f.user_id, f.source, f.bot_id, f.name) == (user_id, source, made.bot_id, name)]
                row = replace(row, bot_id=made.bot_id, conversation_id=made.conversation_id, task_id=made.task_id, version=max(before, default=0) + 1)
                self._content[row.id] = made.content
            self.rows[row.id] = row
            return row

    async def used(self, user_id: str) -> int:
        return sum(f.size for f in self.rows.values() if f.user_id == user_id and f.status != "deleted")

    async def get(self, user_id: str, file_id: str) -> File | None:
        row = self.rows.get(file_id)
        return row if row and row.user_id == user_id and row.status != "deleted" else None

    async def list(self, user_id: str) -> list[File]:
        """Newest first."""
        mine = [f for f in self.rows.values() if f.user_id == user_id and f.status == "ready"]
        return sorted(mine, key=lambda f: f.created_at, reverse=True)

    async def for_tasks(self, user_id: str, task_ids: list[str]) -> list[File]:
        """Oldest first."""
        return [f for f in reversed(await self.list(user_id)) if f.task_id in task_ids]

    async def content(self, user_id: str, file_id: str) -> dict[str, Any] | None:
        return self._content.get(file_id) if await self.get(user_id, file_id) else None

    async def ready(self, file_id: str, mime: str, pages: int) -> File | None:
        row = self.rows.get(file_id)
        if row is None or row.status != "waiting":
            return None
        self.rows[file_id] = replace(row, status="ready", mime=mime, pages=pages)
        return self.rows[file_id]

    async def attach(self, user_id: str, ids: list[str], conversation_id: str, bot_id: str | None) -> None:
        for row in list(self.rows.values()):
            if row.id in ids and row.user_id == user_id and row.conversation_id is None:
                self.rows[row.id] = replace(row, conversation_id=conversation_id, bot_id=bot_id)

    async def hide(self, user_id: str, file_id: str) -> bool:
        if await self.get(user_id, file_id) is None:
            return False
        self.rows[file_id] = replace(self.rows[file_id], status="deleted")
        return True

    async def hide_for_bot(self, user_id: str, bot_id: str) -> None:
        for row in list(self.rows.values()):
            if row.user_id == user_id and row.bot_id == bot_id:
                self.rows[row.id] = replace(row, status="deleted")

    async def leftovers(self) -> list[str]:
        """Hide what was never finished or never sent, then say whose contents can go."""
        now = _now()
        for row in list(self.rows.values()):
            age = now - row.created_at
            unused = row.status == "ready" and row.source == "upload" and row.conversation_id is None and age > UNUSED_TIME
            if unused or (row.status == "waiting" and age > UPLOAD_TIME):
                self.rows[row.id] = replace(row, status="deleted")
        return [r.id for r in self.rows.values() if r.status == "deleted" and now - r.created_at > UPLOAD_TIME][:100]

    async def forget(self, file_id: str) -> None:
        self.rows.pop(file_id, None)


_COLUMNS = "id::text, user_id, name, mime, size, pages, source, status, created_at, bot_id, conversation_id, task_id, version"


def _row(row: asyncpg.Record | None) -> File | None:
    return File(**dict(row)) if row is not None else None


class FilesRepository:
    def __init__(self, pool: asyncpg.Pool) -> None:
        self._pool = pool

    async def add(self, user_id: str, name: str, mime: str, size: int, source: str, space: int | None, made: Made | None = None) -> File | None:
        """Hold a place for it. None when it doesn't fit in the user's space (in bytes; None = no limit)."""
        kept = made or Made({})
        async with self._pool.acquire() as conn, conn.transaction():
            # One at a time per user, so two uploads can't both take the last of the space.
            await conn.execute("SELECT pg_advisory_xact_lock(hashtextextended('files:' || $1, 0))", user_id)
            if space is not None and await self._used(conn, user_id) + size > space:
                return None
            return _row(await conn.fetchrow(
                f"""
                INSERT INTO files (user_id, name, mime, size, source, bot_id, conversation_id, task_id, content, version)
                VALUES ($1, $2, $3, $4, $5, $6, $7, $8, $9::jsonb, CASE WHEN $5 = 'made' THEN (
                    SELECT COALESCE(MAX(version), 0) + 1 FROM files
                    WHERE user_id = $1 AND source = 'made' AND name = $2 AND bot_id IS NOT DISTINCT FROM $6
                ) ELSE 1 END)
                RETURNING {_COLUMNS}
                """,
                user_id, name, mime, size, source, kept.bot_id, kept.conversation_id, kept.task_id,
                json.dumps(kept.content) if made is not None else None,
            ))

    @staticmethod
    async def _used(conn, user_id: str) -> int:
        return int(await conn.fetchval("SELECT COALESCE(SUM(size), 0) FROM files WHERE user_id = $1 AND status <> 'deleted'", user_id))

    async def used(self, user_id: str) -> int:
        return await self._used(self._pool, user_id)

    async def get(self, user_id: str, file_id: str) -> File | None:
        return _row(await self._pool.fetchrow(
            f"SELECT {_COLUMNS} FROM files WHERE id::text = $1 AND user_id = $2 AND status <> 'deleted'", file_id, user_id
        ))

    async def list(self, user_id: str) -> list[File]:
        """Newest first."""
        rows = await self._pool.fetch(
            f"SELECT {_COLUMNS} FROM files WHERE user_id = $1 AND status = 'ready' ORDER BY created_at DESC", user_id
        )
        return [File(**dict(r)) for r in rows]

    async def for_tasks(self, user_id: str, task_ids: list[str]) -> list[File]:
        """Oldest first."""
        rows = await self._pool.fetch(
            f"SELECT {_COLUMNS} FROM files WHERE user_id = $1 AND task_id = ANY($2::text[]) AND status = 'ready' ORDER BY created_at",
            user_id, task_ids,
        )
        return [File(**dict(r)) for r in rows]

    async def content(self, user_id: str, file_id: str) -> dict[str, Any] | None:
        found = await self._pool.fetchval(
            "SELECT content FROM files WHERE id::text = $1 AND user_id = $2 AND status <> 'deleted'", file_id, user_id
        )
        return json.loads(found) if isinstance(found, str) else found

    async def ready(self, file_id: str, mime: str, pages: int) -> File | None:
        return _row(await self._pool.fetchrow(
            f"UPDATE files SET status = 'ready', mime = $2, pages = $3 WHERE id = $1::uuid AND status = 'waiting' RETURNING {_COLUMNS}",
            file_id, mime, pages,
        ))

    async def attach(self, user_id: str, ids: list[str], conversation_id: str, bot_id: str | None) -> None:
        await self._pool.execute(
            "UPDATE files SET conversation_id = $3, bot_id = $4 WHERE user_id = $1 AND id::text = ANY($2::text[]) AND conversation_id IS NULL",
            user_id, ids, conversation_id, bot_id,
        )

    async def hide(self, user_id: str, file_id: str) -> bool:
        done = await self._pool.execute(
            "UPDATE files SET status = 'deleted' WHERE id::text = $1 AND user_id = $2 AND status <> 'deleted'", file_id, user_id
        )
        return done.endswith(" 1")

    async def hide_for_bot(self, user_id: str, bot_id: str) -> None:
        await self._pool.execute("UPDATE files SET status = 'deleted' WHERE user_id = $1 AND bot_id = $2", user_id, bot_id)

    async def leftovers(self) -> list[str]:
        """Hide what was never finished or never sent, then say whose contents can go."""
        await self._pool.execute(
            """
            UPDATE files SET status = 'deleted'
            WHERE (status = 'waiting' AND created_at < NOW() - $1::interval)
               OR (status = 'ready' AND source = 'upload' AND conversation_id IS NULL AND created_at < NOW() - $2::interval)
            """,
            UPLOAD_TIME, UNUSED_TIME,
        )
        rows = await self._pool.fetch(
            "SELECT id::text FROM files WHERE status = 'deleted' AND created_at < NOW() - $1::interval ORDER BY created_at LIMIT 100", UPLOAD_TIME
        )
        return [r["id"] for r in rows]

    async def forget(self, file_id: str) -> None:
        await self._pool.execute("DELETE FROM files WHERE id = $1::uuid AND status = 'deleted'", file_id)


def files_store(pool: asyncpg.Pool | None):
    return FilesRepository(pool) if pool is not None else InMemoryFiles()
