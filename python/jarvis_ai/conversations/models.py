from dataclasses import dataclass
from datetime import datetime
from typing import Any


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


@dataclass(frozen=True)
class Message:
    id: str
    conversation_id: str
    user_id: str
    role: str
    content: str
    metadata: dict[str, Any]
    created_at: datetime
