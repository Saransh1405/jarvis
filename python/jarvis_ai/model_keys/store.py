"""Where users' own model keys are kept."""

from dataclasses import dataclass, replace

import asyncpg


@dataclass(frozen=True)
class ModelKey:
    user_id: str
    provider: str
    model: str
    key_enc: str
    key_hint: str
    active: bool = False


class InMemoryModelKeys:
    def __init__(self) -> None:
        self.rows: dict[tuple[str, str], ModelKey] = {}

    async def list(self, user_id: str) -> list[ModelKey]:
        return sorted((k for k in self.rows.values() if k.user_id == user_id), key=lambda k: k.provider)

    async def save_active(self, key: ModelKey) -> None:
        self.rows[(key.user_id, key.provider)] = key
        await self.set_active(key.user_id, key.provider)

    async def set_active(self, user_id: str, provider: str | None) -> None:
        for row in await self.list(user_id):
            self.rows[(user_id, row.provider)] = replace(row, active=row.provider == provider)

    async def delete(self, user_id: str, provider: str) -> None:
        self.rows.pop((user_id, provider), None)


class ModelKeysRepository:
    def __init__(self, pool: asyncpg.Pool) -> None:
        self._pool = pool

    async def list(self, user_id: str) -> list[ModelKey]:
        rows = await self._pool.fetch(
            """
            SELECT user_id, provider, model, key_enc, key_hint, active
            FROM user_model_keys WHERE user_id = $1 ORDER BY provider
            """,
            user_id,
        )
        return [ModelKey(**dict(row)) for row in rows]

    async def save_active(self, key: ModelKey) -> None:
        async with self._pool.acquire() as conn, conn.transaction():
            await conn.execute(
                """
                INSERT INTO user_model_keys (user_id, provider, model, key_enc, key_hint)
                VALUES ($1, $2, $3, $4, $5)
                ON CONFLICT (user_id, provider) DO UPDATE SET
                    model = EXCLUDED.model,
                    key_enc = EXCLUDED.key_enc,
                    key_hint = EXCLUDED.key_hint,
                    updated_at = NOW()
                """,
                key.user_id,
                key.provider,
                key.model,
                key.key_enc,
                key.key_hint,
            )
            await conn.execute(_SET_ACTIVE, key.user_id, key.provider)

    async def set_active(self, user_id: str, provider: str | None) -> None:
        await self._pool.execute(_SET_ACTIVE, user_id, provider or "")

    async def delete(self, user_id: str, provider: str) -> None:
        await self._pool.execute(
            "DELETE FROM user_model_keys WHERE user_id = $1 AND provider = $2", user_id, provider
        )


_SET_ACTIVE = "UPDATE user_model_keys SET active = (provider = $2) WHERE user_id = $1"
