"""Where Google connections and in-progress sign-ins are kept."""

from dataclasses import dataclass, replace
from datetime import datetime, timezone

import asyncpg


@dataclass(frozen=True)
class GoogleConnection:
    user_id: str
    google_sub: str
    email: str
    scopes: tuple[str, ...]
    refresh_token_enc: str
    status: str = "active"  # active | expired


@dataclass(frozen=True)
class OAuthState:
    state_hash: str
    user_id: str
    service: str
    code_verifier: str
    expires_at: datetime


class InMemoryGoogleStore:
    def __init__(self) -> None:
        self.connections: dict[str, GoogleConnection] = {}
        self.states: dict[str, OAuthState] = {}

    async def get(self, user_id: str) -> GoogleConnection | None:
        return self.connections.get(user_id)

    async def save(self, conn: GoogleConnection) -> None:
        self.connections[conn.user_id] = conn

    async def mark_expired(self, user_id: str, refresh_token_enc: str) -> None:
        conn = self.connections.get(user_id)
        if conn is not None and conn.refresh_token_enc == refresh_token_enc:
            self.connections[user_id] = replace(conn, status="expired")

    async def delete(self, user_id: str) -> None:
        self.connections.pop(user_id, None)

    async def add_state(self, state: OAuthState) -> None:
        self.states[state.state_hash] = state

    async def take_state(self, state_hash: str, user_id: str) -> OAuthState | None:
        state = self.states.get(state_hash)
        if state is None or state.user_id != user_id:
            return None
        del self.states[state_hash]
        return state if state.expires_at > datetime.now(timezone.utc) else None


class GoogleRepository:
    def __init__(self, pool: asyncpg.Pool) -> None:
        self._pool = pool

    async def get(self, user_id: str) -> GoogleConnection | None:
        row = await self._pool.fetchrow(
            """
            SELECT user_id, google_sub, email, scopes, refresh_token_enc, status
            FROM google_connections WHERE user_id = $1
            """,
            user_id,
        )
        if row is None:
            return None
        return GoogleConnection(**{**dict(row), "scopes": tuple(row["scopes"])})

    async def save(self, conn: GoogleConnection) -> None:
        await self._pool.execute(
            """
            INSERT INTO google_connections (user_id, google_sub, email, scopes, refresh_token_enc, status)
            VALUES ($1, $2, $3, $4, $5, $6)
            ON CONFLICT (user_id) DO UPDATE SET
                google_sub = EXCLUDED.google_sub,
                email = EXCLUDED.email,
                scopes = EXCLUDED.scopes,
                refresh_token_enc = EXCLUDED.refresh_token_enc,
                status = EXCLUDED.status,
                updated_at = NOW()
            """,
            conn.user_id,
            conn.google_sub,
            conn.email,
            list(conn.scopes),
            conn.refresh_token_enc,
            conn.status,
        )

    async def mark_expired(self, user_id: str, refresh_token_enc: str) -> None:
        """Only for the token that failed, so a reconnect that just happened is not undone."""
        await self._pool.execute(
            """
            UPDATE google_connections SET status = 'expired', updated_at = NOW()
            WHERE user_id = $1 AND refresh_token_enc = $2
            """,
            user_id,
            refresh_token_enc,
        )

    async def delete(self, user_id: str) -> None:
        await self._pool.execute("DELETE FROM google_connections WHERE user_id = $1", user_id)

    async def add_state(self, state: OAuthState) -> None:
        await self._pool.execute("DELETE FROM google_oauth_states WHERE expires_at < NOW()")
        await self._pool.execute(
            """
            INSERT INTO google_oauth_states (state_hash, user_id, service, code_verifier, expires_at)
            VALUES ($1, $2, $3, $4, $5)
            """,
            state.state_hash,
            state.user_id,
            state.service,
            state.code_verifier,
            state.expires_at,
        )

    async def take_state(self, state_hash: str, user_id: str) -> OAuthState | None:
        row = await self._pool.fetchrow(
            """
            DELETE FROM google_oauth_states WHERE state_hash = $1 AND user_id = $2
            RETURNING state_hash, user_id, service, code_verifier, expires_at
            """,
            state_hash,
            user_id,
        )
        if row is None or row["expires_at"] <= datetime.now(timezone.utc):
            return None
        return OAuthState(**dict(row))
