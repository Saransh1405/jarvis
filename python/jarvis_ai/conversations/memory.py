"""In-memory conversations store for tests."""

from dataclasses import replace
from datetime import datetime, timezone
from typing import Any
from uuid import uuid4

from jarvis_ai.conversations.models import Conversation, Message, title_from


class InMemoryConversationsStore:
    def __init__(self) -> None:
        self._conversations: dict[str, Conversation] = {}
        self._messages: dict[str, list[Message]] = {}
        self._summaries: dict[str, str] = {}

    async def create_conversation(
        self,
        user_id: str,
        *,
        channel: str = "web",
        channel_chat_id: str | None = None,
        bot_id: str | None = None,
    ) -> str:
        conv_id = str(uuid4())
        now = datetime.now(timezone.utc)
        self._conversations[conv_id] = Conversation(
            id=conv_id,
            user_id=user_id,
            title=None,
            created_at=now,
            updated_at=now,
            channel=channel,
            channel_chat_id=channel_chat_id,
            bot_id=bot_id,
        )
        self._messages[conv_id] = []
        return conv_id

    async def create_group(self, user_id: str, title: str, members: list[str]) -> Conversation:
        conv_id = await self.create_conversation(user_id)
        self._conversations[conv_id] = replace(self._conversations[conv_id], title=title, members=tuple(members))
        return self._conversations[conv_id]

    async def update_group(
        self, user_id: str, conversation_id: str, *, title: str | None = None, members: list[str] | None = None
    ) -> Conversation | None:
        conv = await self.get_conversation(user_id, conversation_id)
        if conv is None or conv.members is None:
            return None
        conv = replace(conv, title=title or conv.title, members=conv.members if members is None else tuple(members))
        self._conversations[conversation_id] = conv
        return conv

    async def list_groups(self, user_id: str, limit: int = 100) -> list[Conversation]:
        groups = [c for c in self._conversations.values() if c.user_id == user_id and c.members is not None]
        return sorted(groups, key=lambda c: c.updated_at, reverse=True)[:limit]

    async def delete_group(self, user_id: str, conversation_id: str) -> bool:
        conv = await self.get_conversation(user_id, conversation_id)
        if conv is None or conv.members is None:
            return False
        for table in (self._conversations, self._messages, self._summaries):
            table.pop(conversation_id, None)
        return True

    async def latest_channel_conversation(
        self, user_id: str, channel: str, channel_chat_id: str
    ) -> str | None:
        matches = [
            conv
            for conv in self._conversations.values()
            if conv.user_id == user_id
            and conv.channel == channel
            and conv.channel_chat_id == channel_chat_id
        ]
        if not matches:
            return None
        matches.sort(key=lambda conv: conv.updated_at, reverse=True)
        return matches[0].id

    async def get_conversation(self, user_id: str, conversation_id: str) -> Conversation | None:
        conv = self._conversations.get(conversation_id)
        if conv is None or conv.user_id != user_id:
            return None
        return conv

    async def touch_conversation(self, conversation_id: str) -> None:
        conv = self._conversations.get(conversation_id)
        if conv is None:
            return
        self._conversations[conversation_id] = replace(conv, updated_at=datetime.now(timezone.utc))

    async def append_message(
        self,
        user_id: str,
        conversation_id: str,
        role: str,
        content: str,
        metadata: dict[str, Any] | None = None,
    ) -> None:
        conv = await self.get_conversation(user_id, conversation_id)
        if conv is None:
            raise ValueError("conversation not found")
        msg = Message(
            id=str(uuid4()),
            conversation_id=conversation_id,
            user_id=user_id,
            role=role,
            content=content,
            metadata=dict(metadata or {}),
            created_at=datetime.now(timezone.utc),
        )
        self._messages.setdefault(conversation_id, []).append(msg)
        if role == "user" and conv.title is None:
            self._conversations[conversation_id] = replace(conv, title=title_from(content))
        await self.touch_conversation(conversation_id)

    async def list_messages(
        self, user_id: str, conversation_id: str, limit: int = 100
    ) -> list[Message]:
        conv = await self.get_conversation(user_id, conversation_id)
        if conv is None:
            return []
        msgs = self._messages.get(conversation_id, [])
        if len(msgs) <= limit:
            return list(msgs)
        return list(msgs[-limit:])

    async def get_summary(self, user_id: str, conversation_id: str) -> str | None:
        conv = await self.get_conversation(user_id, conversation_id)
        if conv is None:
            return None
        return self._summaries.get(conversation_id)

    async def set_summary(self, user_id: str, conversation_id: str, summary: str) -> None:
        conv = await self.get_conversation(user_id, conversation_id)
        if conv is None:
            return
        self._summaries[conversation_id] = summary

    async def count_user_messages(self, user_id: str, conversation_id: str) -> int:
        conv = await self.get_conversation(user_id, conversation_id)
        if conv is None:
            return 0
        return sum(1 for message in self._messages.get(conversation_id, []) if message.role == "user")

    async def latest_user_message_id(self, user_id: str, conversation_id: str) -> str | None:
        conv = await self.get_conversation(user_id, conversation_id)
        if conv is None:
            return None
        for message in reversed(self._messages.get(conversation_id, [])):
            if message.role == "user":
                return message.id
        return None

    async def delete_for_bot(self, user_id: str, bot_id: str) -> None:
        for conv in list(self._conversations.values()):
            if conv.user_id == user_id and conv.bot_id == bot_id:
                for table in (self._conversations, self._messages, self._summaries):
                    table.pop(conv.id, None)
            elif conv.user_id == user_id and conv.members is not None:
                self._conversations[conv.id] = replace(conv, members=tuple(m for m in conv.members if m != bot_id))

    async def list_conversations(
        self, user_id: str, limit: int = 20, bot_id: str | None = None
    ) -> list[Conversation]:
        """One bot's chats, without groups. None = the main bot's."""
        convs = [c for c in self._conversations.values() if c.user_id == user_id and c.bot_id == bot_id and c.members is None]
        convs.sort(key=lambda c: c.updated_at, reverse=True)
        return convs[:limit]
