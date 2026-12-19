"""In-memory pending actions for tests."""

from datetime import datetime, timezone
from typing import Any
from uuid import uuid4

from jarvis_ai.actions.models import PendingActionRecord


class InMemoryPendingActionsStore:
    def __init__(self) -> None:
        self._items: dict[str, PendingActionRecord] = {}

    async def create(
        self,
        user_id: str,
        tool_call_id: str,
        tool_name: str,
        arguments: dict[str, Any],
        messages: list[dict[str, Any]],
        conversation_id: str | None = None,
        task_id: str | None = None,
    ) -> str:
        action_id = str(uuid4())
        self._items[action_id] = PendingActionRecord(
            id=action_id,
            user_id=user_id,
            conversation_id=conversation_id,
            tool_call_id=tool_call_id,
            tool_name=tool_name,
            arguments=arguments,
            messages=messages,
            status="pending",
            created_at=datetime.now(timezone.utc),
            task_id=task_id,
        )
        return action_id

    async def get_for_user(self, action_id: str, user_id: str) -> PendingActionRecord | None:
        record = self._items.get(action_id)
        if record is None or record.user_id != user_id:
            return None
        return record

    async def set_status(
        self,
        action_id: str,
        user_id: str,
        status: str,
        *,
        only_if: str | None = "pending",
    ) -> bool:
        record = self._items.get(action_id)
        if record is None or record.user_id != user_id:
            return False
        if only_if is not None and record.status != only_if:
            return False
        self._items[action_id] = PendingActionRecord(
            id=record.id,
            user_id=record.user_id,
            conversation_id=record.conversation_id,
            tool_call_id=record.tool_call_id,
            tool_name=record.tool_name,
            arguments=record.arguments,
            messages=record.messages,
            status=status,
            created_at=record.created_at,
            task_id=record.task_id,
        )
        return True

    async def list_pending(self, user_id: str, limit: int = 10) -> list[PendingActionRecord]:
        rows = [
            record
            for record in self._items.values()
            if record.user_id == user_id and record.status == "pending"
        ]
        rows.sort(key=lambda record: record.created_at)
        return rows[:limit]
