"""Apps a user added themselves. Their sign-ins are kept with the other apps', in app_connections."""

import json
from dataclasses import asdict, dataclass, field

import asyncpg


@dataclass(frozen=True)
class OwnApp:
    id: str  # own_ and random letters, so it can never be a catalog app's
    user_id: str
    name: str
    url: str
    sign_in: str  # oauth | key | none
    oauth: dict = field(default_factory=dict)  # where to sign in, and our registration there
    key_enc: str = ""
    tools: list[dict] = field(default_factory=list)
    bots: list[str] = field(default_factory=list)  # who may use it: "main" and bot ids
    fetched_at: float = 0.0  # when the tool list was last read


class InMemoryOwnStore:
    def __init__(self) -> None:
        self.apps: dict[str, OwnApp] = {}

    async def list(self, user_id: str) -> list[OwnApp]:
        return [a for a in self.apps.values() if a.user_id == user_id]

    async def get(self, user_id: str, app_id: str) -> OwnApp | None:
        found = self.apps.get(app_id)
        return found if found is not None and found.user_id == user_id else None

    async def save(self, app: OwnApp) -> None:
        self.apps[app.id] = app

    async def delete(self, user_id: str, app_id: str) -> None:
        if await self.get(user_id, app_id) is not None:
            del self.apps[app_id]


_COLUMNS = ("id", "user_id", "name", "url", "sign_in", "oauth", "key_enc", "tools", "bots", "fetched_at")
_JSON = ("oauth", "tools", "bots")


def _app(row) -> OwnApp:
    return OwnApp(**{k: json.loads(row[k]) if k in _JSON else row[k] for k in _COLUMNS})


class OwnRepository:
    def __init__(self, pool: asyncpg.Pool) -> None:
        self._pool = pool

    async def list(self, user_id: str) -> list[OwnApp]:
        rows = await self._pool.fetch(f"SELECT {', '.join(_COLUMNS)} FROM own_apps WHERE user_id = $1 ORDER BY created_at", user_id)
        return [_app(r) for r in rows]

    async def get(self, user_id: str, app_id: str) -> OwnApp | None:
        row = await self._pool.fetchrow(f"SELECT {', '.join(_COLUMNS)} FROM own_apps WHERE id = $1 AND user_id = $2", app_id, user_id)
        return _app(row) if row is not None else None

    async def save(self, app: OwnApp) -> None:
        values = [json.dumps(v) if k in _JSON else v for k, v in asdict(app).items()]
        changes = ", ".join(f"{k} = EXCLUDED.{k}" for k in _COLUMNS if k not in ("id", "user_id"))
        await self._pool.execute(
            f"INSERT INTO own_apps ({', '.join(asdict(app))}) VALUES ({', '.join(f'${i}' for i in range(1, len(values) + 1))}) "
            f"ON CONFLICT (id) DO UPDATE SET {changes} WHERE own_apps.user_id = EXCLUDED.user_id",
            *values,
        )

    async def delete(self, user_id: str, app_id: str) -> None:
        await self._pool.execute("DELETE FROM own_apps WHERE id = $1 AND user_id = $2", app_id, user_id)
