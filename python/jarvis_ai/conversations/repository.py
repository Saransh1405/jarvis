"""Postgres-backed conversations storage."""

import json
from datetime import datetime
from typing import Any

import asyncpg

from jarvis_ai.conversations.models import Conversation, Message, title_from


def _row_to_conversation(row: asyncpg.Record) -> Conversation:
    return Conversation(
        id=str(row["id"]),
        user_id=str(row["user_id"]),
        title=row["title"],
        created_at=row["created_at"],
        updated_at=row["updated_at"],
        bot_id=row["bot_id"],
        members=None if row["members"] is None else tuple(row["members"]),
    )


def _row_to_message(row: asyncpg.Record) -> Message:
    meta = row["metadata"]
    if isinstance(meta, str):
        meta = json.loads(meta)
    return Message(
        id=str(row["id"]),
        conversation_id=str(row["conversation_id"]),
        user_id=str(row["user_id"]),
        role=str(row["role"]),
        content=str(row["content"]),
        metadata=dict(meta or {}),
        created_at=row["created_at"],
    )


class ConversationsRepository:
    """Persist chat threads per user."""

    def __init__(self, pool: asyncpg.Pool) -> None:
        self._pool = pool

    async def create_conversation(
        self,
        user_id: str,
        *,
        channel: str = "web",
        channel_chat_id: str | None = None,
        bot_id: str | None = None,
    ) -> str:
        row = await self._pool.fetchrow(
            """
            INSERT INTO conversations (user_id, channel, channel_chat_id, bot_id)
            VALUES ($1, $2, $3, $4)
            RETURNING id::text
            """,
            user_id,
            channel,
            channel_chat_id,
            bot_id,
        )
        assert row is not None
        return str(row["id"])

    async def create_group(self, user_id: str, title: str, members: list[str]) -> Conversation:
        row = await self._pool.fetchrow(
            """
            INSERT INTO conversations (user_id, title, members) VALUES ($1, $2, $3::text[])
            RETURNING id, user_id, title, created_at, updated_at, bot_id, members
            """,
            user_id,
            title,
            members,
        )
        assert row is not None
        return _row_to_conversation(row)

    async def update_group(
        self, user_id: str, conversation_id: str, *, title: str | None = None, members: list[str] | None = None
    ) -> Conversation | None:
        try:
            row = await self._pool.fetchrow(
                """
                UPDATE conversations SET title = COALESCE($3, title), members = COALESCE($4::text[], members)
                WHERE user_id = $1 AND id = $2::uuid AND members IS NOT NULL
                RETURNING id, user_id, title, created_at, updated_at, bot_id, members
                """,
                user_id,
                conversation_id,
                title,
                members,
            )
        except asyncpg.DataError:  # not an id at all
            return None
        return _row_to_conversation(row) if row is not None else None

    async def list_groups(self, user_id: str, limit: int = 100) -> list[Conversation]:
        rows = await self._pool.fetch(
            """
            SELECT id, user_id, title, created_at, updated_at, bot_id, members
            FROM conversations
            WHERE user_id = $1 AND members IS NOT NULL
            ORDER BY updated_at DESC
            LIMIT $2
            """,
            user_id,
            limit,
        )
        return [_row_to_conversation(row) for row in rows]

    async def delete_group(self, user_id: str, conversation_id: str) -> bool:
        """With its messages, and the questions still open in it."""
        try:
            async with self._pool.acquire() as conn, conn.transaction():
                gone = await conn.fetchval(
                    "DELETE FROM conversations WHERE user_id = $1 AND id = $2::uuid AND members IS NOT NULL RETURNING id::text",
                    user_id,
                    conversation_id,
                )
                if gone is not None:
                    await conn.execute("DELETE FROM pending_actions WHERE user_id = $1 AND conversation_id = $2", user_id, gone)
        except asyncpg.DataError:
            return False
        return gone is not None

    async def latest_channel_conversation(
        self, user_id: str, channel: str, channel_chat_id: str
    ) -> str | None:
        row = await self._pool.fetchrow(
            """
            SELECT id::text
            FROM conversations
            WHERE user_id = $1 AND channel = $2 AND channel_chat_id = $3
            ORDER BY updated_at DESC
            LIMIT 1
            """,
            user_id,
            channel,
            channel_chat_id,
        )
        if row is None:
            return None
        return str(row["id"])

    async def get_conversation(self, user_id: str, conversation_id: str) -> Conversation | None:
        row = await self._pool.fetchrow(
            """
            SELECT id, user_id, title, created_at, updated_at, bot_id, members
            FROM conversations
            WHERE user_id = $1 AND id = $2::uuid
            """,
            user_id,
            conversation_id,
        )
        if row is None:
            return None
        return _row_to_conversation(row)

    async def touch_conversation(self, conversation_id: str) -> None:
        await self._pool.execute(
            """
            UPDATE conversations SET updated_at = NOW()
            WHERE id = $1::uuid
            """,
            conversation_id,
        )

    async def append_message(
        self,
        user_id: str,
        conversation_id: str,
        role: str,
        content: str,
        metadata: dict[str, Any] | None = None,
    ) -> None:
        await self._pool.execute(
            """
            INSERT INTO messages (conversation_id, user_id, role, content, metadata)
            VALUES ($1::uuid, $2, $3, $4, $5::jsonb)
            """,
            conversation_id,
            user_id,
            role,
            content,
            json.dumps(metadata or {}),
        )
        await self._pool.execute(
            """
            UPDATE conversations SET updated_at = NOW(), title = COALESCE(title, $2)
            WHERE id = $1::uuid
            """,
            conversation_id,
            title_from(content) if role == "user" else None,
        )

    async def list_messages(
        self, user_id: str, conversation_id: str, limit: int = 100
    ) -> list[Message]:
        rows = await self._pool.fetch(
            """
            SELECT id, conversation_id, user_id, role, content, metadata, created_at
            FROM (
                SELECT m.id, m.conversation_id, m.user_id, m.role, m.content, m.metadata, m.created_at
                FROM messages m
                INNER JOIN conversations c ON c.id = m.conversation_id
                WHERE c.user_id = $1 AND m.conversation_id = $2::uuid
                ORDER BY m.created_at DESC
                LIMIT $3
            ) recent
            ORDER BY created_at ASC
            """,
            user_id,
            conversation_id,
            limit,
        )
        return [_row_to_message(row) for row in rows]

    async def get_summary(self, user_id: str, conversation_id: str) -> str | None:
        value = await self._pool.fetchval(
            """
            SELECT summary
            FROM conversations
            WHERE user_id = $1 AND id = $2::uuid
            """,
            user_id,
            conversation_id,
        )
        if value is None:
            return None
        text = str(value).strip()
        return text or None

    async def set_summary(self, user_id: str, conversation_id: str, summary: str) -> None:
        await self._pool.execute(
            """
            UPDATE conversations
            SET summary = $3, updated_at = NOW()
            WHERE user_id = $1 AND id = $2::uuid
            """,
            user_id,
            conversation_id,
            summary,
        )

    async def count_user_messages(self, user_id: str, conversation_id: str) -> int:
        value = await self._pool.fetchval(
            """
            SELECT COUNT(*)
            FROM messages m
            INNER JOIN conversations c ON c.id = m.conversation_id
            WHERE c.user_id = $1 AND m.conversation_id = $2::uuid AND m.role = 'user'
            """,
            user_id,
            conversation_id,
        )
        return int(value or 0)

    async def latest_user_message_id(self, user_id: str, conversation_id: str) -> str | None:
        value = await self._pool.fetchval(
            """
            SELECT m.id::text
            FROM messages m
            INNER JOIN conversations c ON c.id = m.conversation_id
            WHERE c.user_id = $1 AND m.conversation_id = $2::uuid AND m.role = 'user'
            ORDER BY m.created_at DESC
            LIMIT 1
            """,
            user_id,
            conversation_id,
        )
        if value is None:
            return None
        return str(value)

    async def delete_for_bot(self, user_id: str, bot_id: str) -> None:
        async with self._pool.acquire() as conn, conn.transaction():
            await conn.execute(
                """
                DELETE FROM pending_actions
                WHERE user_id = $1 AND conversation_id IN (
                    SELECT id::text FROM conversations WHERE user_id = $1 AND bot_id = $2
                )
                """,
                user_id,
                bot_id,
            )
            await conn.execute("DELETE FROM conversations WHERE user_id = $1 AND bot_id = $2", user_id, bot_id)
            # Its groups stay, with what it said in them.
            await conn.execute("DELETE FROM pending_actions WHERE user_id = $1 AND bot_id = $2", user_id, bot_id)
            await conn.execute(
                "UPDATE conversations SET members = array_remove(members, $2) WHERE user_id = $1 AND $2 = ANY(members)", user_id, bot_id
            )

    async def list_conversations(
        self, user_id: str, limit: int = 20, bot_id: str | None = None
    ) -> list[Conversation]:
        """One bot's chats, without groups. None = the main bot's."""
        rows = await self._pool.fetch(
            """
            SELECT id, user_id, title, created_at, updated_at, bot_id, members
            FROM conversations
            WHERE user_id = $1 AND bot_id IS NOT DISTINCT FROM $3::text AND members IS NULL
            ORDER BY updated_at DESC
            LIMIT $2
            """,
            user_id,
            limit,
            bot_id,
        )
        return [_row_to_conversation(row) for row in rows]
