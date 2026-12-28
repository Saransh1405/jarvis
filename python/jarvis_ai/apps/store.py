"""Where app connections and in-progress sign-ins are kept."""

import asyncio
from collections.abc import Iterable
from collections import defaultdict
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from dataclasses import dataclass, replace
from datetime import datetime, timedelta, timezone

import asyncpg


KEEP_CHANGES = timedelta(days=2)


@dataclass(frozen=True)
class AppConnection:
    user_id: str
    app: str
    account: str
    tokens_enc: str
    status: str = "active"  # active | expired


@dataclass(frozen=True)
class AppSignIn:
    state_hash: str
    user_id: str
    app: str
    code_verifier: str
    expires_at: datetime


@dataclass(frozen=True)
class AppRegistration:
    """Jarvis's own registration with an app that lets it register itself. One per web address."""

    app: str
    redirect_uri: str
    client_id: str
    secret_enc: str = ""


class Held:
    """A connection nobody else can change until we let go. Set tokens_enc or expired to change it."""

    def __init__(self, conn: AppConnection | None) -> None:
        self.conn = conn
        self.tokens_enc: str | None = None
        self.expired = False

    def changed(self) -> AppConnection | None:
        if self.conn is None or (self.tokens_enc is None and not self.expired):
            return None
        return replace(self.conn, tokens_enc=self.tokens_enc or self.conn.tokens_enc, status="expired" if self.expired else "active")


class InMemoryAppsStore:
    def __init__(self) -> None:
        self.connections: dict[tuple[str, str], AppConnection] = {}
        self.sign_ins: dict[str, AppSignIn] = {}
        self.registrations: dict[tuple[str, str], AppRegistration] = {}
        self.changes: list[tuple[str, str, str, datetime]] = []
        self._locks: dict[tuple[str, str], asyncio.Lock] = defaultdict(asyncio.Lock)

    async def get(self, user_id: str, app: str) -> AppConnection | None:
        return self.connections.get((user_id, app))

    async def list(self, user_id: str) -> list[AppConnection]:
        return [c for c in self.connections.values() if c.user_id == user_id]

    async def save(self, conn: AppConnection) -> None:
        self.connections[(conn.user_id, conn.app)] = conn

    @asynccontextmanager
    async def hold(self, user_id: str, app: str) -> AsyncIterator[Held]:
        async with self._locks[(user_id, app)]:
            held = Held(self.connections.get((user_id, app)))
            yield held
            if (new := held.changed()) is not None:
                self.connections[(user_id, app)] = new

    async def delete(self, user_id: str, app: str) -> None:
        self.connections.pop((user_id, app), None)

    async def add_sign_in(self, sign_in: AppSignIn) -> None:
        self.sign_ins[sign_in.state_hash] = sign_in

    async def take_sign_in(self, state_hash: str, user_id: str, app: str) -> AppSignIn | None:
        found = self.sign_ins.get(state_hash)
        if found is None or (found.user_id, found.app) != (user_id, app):
            return None
        del self.sign_ins[state_hash]
        return found if found.expires_at > datetime.now(timezone.utc) else None

    async def registration(self, app: str, redirect_uri: str) -> AppRegistration | None:
        return self.registrations.get((app, redirect_uri))

    async def add_registration(self, new: AppRegistration) -> AppRegistration:
        return self.registrations.setdefault((new.app, new.redirect_uri), new)

    async def forget_registration(self, old: AppRegistration) -> None:
        if self.registrations.get((old.app, old.redirect_uri)) == old:
            del self.registrations[(old.app, old.redirect_uri)]

    async def add_changes(self, user_id: str, app: str, things: Iterable[str]) -> None:
        """What Jarvis just made or changed there."""
        now = datetime.now(timezone.utc)
        self.changes = [c for c in self.changes if c[3] > now - KEEP_CHANGES] + [(user_id, app, thing, now) for thing in things]

    async def list_changes(self, user_id: str, app: str, since: datetime) -> list[tuple[str, datetime]]:
        return [(thing, at) for user, name, thing, at in self.changes if (user, name) == (user_id, app) and at >= since]

    async def find_changes(self, app: str, things: Iterable[str], since: datetime) -> list[tuple[str, datetime]]:
        """The same for certain things, whoever's Jarvis did it."""
        return [(thing, at) for _, name, thing, at in self.changes if name == app and thing in set(things) and at >= since]


_COLUMNS = "user_id, app, account, tokens_enc, status"


class AppsRepository:
    def __init__(self, pool: asyncpg.Pool) -> None:
        self._pool = pool

    async def get(self, user_id: str, app: str) -> AppConnection | None:
        row = await self._pool.fetchrow(f"SELECT {_COLUMNS} FROM app_connections WHERE user_id = $1 AND app = $2", user_id, app)
        return AppConnection(**dict(row)) if row is not None else None

    async def list(self, user_id: str) -> list[AppConnection]:
        rows = await self._pool.fetch(f"SELECT {_COLUMNS} FROM app_connections WHERE user_id = $1", user_id)
        return [AppConnection(**dict(row)) for row in rows]

    async def save(self, conn: AppConnection) -> None:
        await self._pool.execute(
            """
            INSERT INTO app_connections (user_id, app, account, tokens_enc, status) VALUES ($1, $2, $3, $4, $5)
            ON CONFLICT (user_id, app) DO UPDATE SET
                account = EXCLUDED.account, tokens_enc = EXCLUDED.tokens_enc, status = EXCLUDED.status, updated_at = NOW()
            """,
            conn.user_id, conn.app, conn.account, conn.tokens_enc, conn.status,
        )

    @asynccontextmanager
    async def hold(self, user_id: str, app: str) -> AsyncIterator[Held]:
        """The web server and the job worker both renew access, and a renewal works only once, so they take turns."""
        async with self._pool.acquire() as db, db.transaction():
            row = await db.fetchrow(
                f"SELECT {_COLUMNS} FROM app_connections WHERE user_id = $1 AND app = $2 FOR UPDATE", user_id, app
            )
            held = Held(AppConnection(**dict(row)) if row is not None else None)
            yield held
            if (new := held.changed()) is not None:
                await db.execute(
                    "UPDATE app_connections SET tokens_enc = $3, status = $4, updated_at = NOW() WHERE user_id = $1 AND app = $2",
                    user_id, app, new.tokens_enc, new.status,
                )

    async def delete(self, user_id: str, app: str) -> None:
        await self._pool.execute("DELETE FROM app_connections WHERE user_id = $1 AND app = $2", user_id, app)

    async def add_sign_in(self, sign_in: AppSignIn) -> None:
        await self._pool.execute("DELETE FROM app_sign_ins WHERE expires_at < NOW()")
        await self._pool.execute(
            "INSERT INTO app_sign_ins (state_hash, user_id, app, code_verifier, expires_at) VALUES ($1, $2, $3, $4, $5)",
            sign_in.state_hash, sign_in.user_id, sign_in.app, sign_in.code_verifier, sign_in.expires_at,
        )

    async def take_sign_in(self, state_hash: str, user_id: str, app: str) -> AppSignIn | None:
        row = await self._pool.fetchrow(
            """
            DELETE FROM app_sign_ins WHERE state_hash = $1 AND user_id = $2 AND app = $3
            RETURNING state_hash, user_id, app, code_verifier, expires_at
            """,
            state_hash, user_id, app,
        )
        if row is None or row["expires_at"] <= datetime.now(timezone.utc):
            return None
        return AppSignIn(**dict(row))

    async def registration(self, app: str, redirect_uri: str) -> AppRegistration | None:
        row = await self._pool.fetchrow(
            "SELECT app, redirect_uri, client_id, secret_enc FROM app_registrations WHERE app = $1 AND redirect_uri = $2", app, redirect_uri
        )
        return AppRegistration(**dict(row)) if row is not None else None

    async def add_registration(self, new: AppRegistration) -> AppRegistration:
        """The one to use: two people can press Connect at once, and the first one saved wins."""
        await self._pool.execute(
            "INSERT INTO app_registrations (app, redirect_uri, client_id, secret_enc) VALUES ($1, $2, $3, $4) ON CONFLICT DO NOTHING",
            new.app, new.redirect_uri, new.client_id, new.secret_enc,
        )
        return await self.registration(new.app, new.redirect_uri) or new

    async def forget_registration(self, old: AppRegistration) -> None:
        await self._pool.execute(
            "DELETE FROM app_registrations WHERE app = $1 AND redirect_uri = $2 AND client_id = $3", old.app, old.redirect_uri, old.client_id
        )

    async def add_changes(self, user_id: str, app: str, things: Iterable[str]) -> None:
        await self._pool.execute("DELETE FROM app_changes WHERE user_id = $1 AND app = $2 AND changed_at < $3", user_id, app, datetime.now(timezone.utc) - KEEP_CHANGES)
        await self._pool.execute("INSERT INTO app_changes (user_id, app, thing) SELECT $1, $2, unnest($3::text[])", user_id, app, list(things))

    async def list_changes(self, user_id: str, app: str, since: datetime) -> list[tuple[str, datetime]]:
        rows = await self._pool.fetch(
            "SELECT thing, changed_at FROM app_changes WHERE user_id = $1 AND app = $2 AND changed_at >= $3", user_id, app, since
        )
        return [(row["thing"], row["changed_at"]) for row in rows]

    async def find_changes(self, app: str, things: Iterable[str], since: datetime) -> list[tuple[str, datetime]]:
        rows = await self._pool.fetch(
            "SELECT thing, changed_at FROM app_changes WHERE app = $1 AND thing = ANY($2::text[]) AND changed_at >= $3", app, list(things), since
        )
        return [(row["thing"], row["changed_at"]) for row in rows]
