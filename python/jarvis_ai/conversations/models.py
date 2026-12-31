from dataclasses import dataclass
from datetime import datetime
from typing import Any


TITLE_CHARS = 60


@dataclass(frozen=True)
class Conversation:
    id: str
    user_id: str
    title: str | None
    created_at: datetime
    updated_at: datetime
    channel: str = "web"
    channel_chat_id: str | None = None
    bot_id: str | None = None  # None = the main bot
    members: tuple[str, ...] | None = None  # the bots of a group chat, by id. None = an ordinary chat


@dataclass(frozen=True)
class Message:
    id: str
    conversation_id: str
    user_id: str
    role: str
    content: str
    metadata: dict[str, Any]
    created_at: datetime


def title_from(message: str) -> str | None:
    """A chat is named after its first message, cut at a word."""
    text = " ".join(message.split())
    if len(text) <= TITLE_CHARS:
        return text or None
    cut = text[:TITLE_CHARS]
    return (cut.rsplit(" ", 1)[0] if " " in cut else cut).rstrip(" ,.;:-") + "…"
