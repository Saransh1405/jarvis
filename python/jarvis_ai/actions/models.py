from dataclasses import dataclass
from datetime import datetime
from typing import Any


@dataclass(frozen=True)
class PendingActionRecord:
    id: str
    user_id: str
    conversation_id: str | None
    tool_call_id: str
    tool_name: str
    arguments: dict[str, Any]
    messages: list[dict[str, Any]]
    status: str
    created_at: datetime
    task_id: str | None = None
    reason: str = ""  # why the user is asked although the bot may do this by itself, see orchestrator/second_look.py
    bot_id: str | None = None  # the bot of a group chat that asked, by its id in bots
