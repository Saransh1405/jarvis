"""Where saved logins and API keys are kept. Only their sealed form is ever stored."""

from dataclasses import dataclass, field, replace
from datetime import datetime, timezone

import asyncpg


@dataclass(frozen=True)
class Item:
    id: str
    user_id: str
    kind: str  # login or key
    name: str
    host: str  # the only website it is for
    url: str  # a login's sign-in page, or where an API starts
    sealed: str = field(repr=False)
    send: str = ""  # a key: bearer, basic, header or query
    field: str = ""  # the header's or query's name
    bots: tuple[str, ...] = ()  # which bots may use it; "main" is the main one
    last_used_at: datetime | None = None

    @property
    def place(self) -> list[str]:
        """Everything that decides where the secret goes."""
        return [self.user_id, self.id, self.kind, self.host, self.send, self.field]


class NameTaken(Exception):
    pass


class InMemoryVaultStore:
    def __init__(self) -> None:
        self.rows: dict[str, Item] = {}
        self.uses: list[tuple[str, str, str]] = []

    async def list(self, user_id: str) -> list[Item]:
        return sorted((r for r in self.rows.values() if r.user_id == user_id), key=lambda r: r.name.lower())

    async def save(self, items: list[Item]) -> None:
        rows = dict(self.rows)
        for item in items:
            if any(r.id != item.id and (r.user_id, r.kind, r.name.lower()) == (item.user_id, item.kind, item.name.lower()) for r in rows.values()):
                raise NameTaken
            rows[item.id] = item
        self.rows = rows

    async def delete(self, user_id: str, ids: list[str]) -> None:
        self.rows = {k: r for k, r in self.rows.items() if not (r.user_id == user_id and k in ids)}
        self.uses = [u for u in self.uses if u[0] in self.rows]

    async def used(self, item: Item, task_id: str) -> None:
        if task_id:
            self.uses.append((item.id, item.user_id, task_id))
        self.rows[item.id] = replace(self.rows[item.id], last_used_at=datetime.now(timezone.utc))

    async def uses_in(self, user_id: str, task_id: str) -> dict[str, int]:
        ids = [i for i, u, t in self.uses if (u, t) == (user_id, task_id)]
        return {i: ids.count(i) for i in ids}


_COLUMNS = "id::text, user_id, kind, name, host, url, sealed, send, field, bots, last_used_at"


class VaultRepository:
    def __init__(self, pool: asyncpg.Pool) -> None:
        self._pool = pool

    async def list(self, user_id: str) -> list[Item]:
        rows = await self._pool.fetch(f"SELECT {_COLUMNS} FROM vault_items WHERE user_id = $1 ORDER BY LOWER(name)", user_id)
        return [Item(**{**dict(row), "bots": tuple(row["bots"])}) for row in rows]

    async def save(self, items: list[Item]) -> None:
        """All of them or none. A row of another user is never touched."""
        try:
            async with self._pool.acquire() as conn, conn.transaction():
                await conn.executemany(
                    """
                    INSERT INTO vault_items (id, user_id, kind, name, host, url, sealed, send, field, bots)
                    VALUES ($1::uuid, $2, $3, $4, $5, $6, $7, $8, $9, $10)
                    ON CONFLICT (id) DO UPDATE SET name = EXCLUDED.name, host = EXCLUDED.host, url = EXCLUDED.url,
                        sealed = EXCLUDED.sealed, send = EXCLUDED.send, field = EXCLUDED.field, bots = EXCLUDED.bots, updated_at = NOW()
                    WHERE vault_items.user_id = EXCLUDED.user_id
                    """,
                    [(i.id, i.user_id, i.kind, i.name, i.host, i.url, i.sealed, i.send, i.field, list(i.bots)) for i in items],
                )
        except asyncpg.UniqueViolationError:
            raise NameTaken from None

    async def delete(self, user_id: str, ids: list[str]) -> None:
        await self._pool.execute("DELETE FROM vault_items WHERE user_id = $1 AND id::text = ANY($2::text[])", user_id, ids)

    async def used(self, item: Item, task_id: str) -> None:
        async with self._pool.acquire() as conn, conn.transaction():
            if task_id:
                await conn.execute("INSERT INTO vault_uses (item_id, user_id, task_id) VALUES ($1::uuid, $2, $3)", item.id, item.user_id, task_id)
            await conn.execute("UPDATE vault_items SET last_used_at = NOW() WHERE id = $1::uuid", item.id)

    async def uses_in(self, user_id: str, task_id: str) -> dict[str, int]:
        rows = await self._pool.fetch(
            "SELECT item_id::text AS id, COUNT(*) AS n FROM vault_uses WHERE user_id = $1 AND task_id = $2 GROUP BY item_id", user_id, task_id
        )
        return {row["id"]: row["n"] for row in rows}


__all__ = ["InMemoryVaultStore", "Item", "NameTaken", "VaultRepository"]
