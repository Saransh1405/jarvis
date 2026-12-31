"""In-memory task store for tests and running without a database."""

import copy
from collections.abc import Iterable
from datetime import datetime, timedelta, timezone
from decimal import Decimal
from typing import Any
from uuid import uuid4

from jarvis_ai.tasks.models import StepSpec, Task, TaskStep

TASK_FIELDS = frozenset({"title", "result", "error", "sources", "started_at", "finished_at", "status", "check_at", "goal", "notes_read"})
STEP_FIELDS = frozenset(
    {
        "status",
        "model_tier",
        "tool",
        "arguments",
        "output",
        "calls",
        "input_tokens",
        "output_tokens",
        "cost_usd",
        "action_id",
        "ask",
        "started_at",
        "finished_at",
    }
)


def _now() -> datetime:
    return datetime.now(timezone.utc)


def check_fields(fields: dict[str, Any], allowed: frozenset[str]) -> None:
    unknown = set(fields) - allowed
    if unknown:
        raise ValueError(f"unknown fields: {sorted(unknown)}")


class InMemoryTasksStore:
    def __init__(self) -> None:
        self._tasks: dict[str, Task] = {}

    async def create(
        self,
        user_id: str,
        title: str,
        request: str,
        *,
        bot_id: str | None = None,
        source: str = "user",
        skill_id: str | None = None,
        input: str | None = None,
        id: str | None = None,
        parent_id: str | None = None,
        said: str | None = None,
        limit_inr: Decimal | None = None,
    ) -> Task:
        now = _now()
        task = Task(
            id=id or str(uuid4()),
            user_id=user_id,
            title=title,
            request=request,
            status="queued",
            created_at=now,
            updated_at=now,
            bot_id=bot_id,
            source=source,
            skill_id=skill_id,
            input=input,
            parent_id=parent_id,
            said=said,
            limit_inr=limit_inr,
        )
        self._tasks[task.id] = task
        return copy.deepcopy(task)

    async def get(self, user_id: str, task_id: str) -> Task | None:
        task = self._tasks.get(task_id)
        if task is None or task.user_id != user_id:
            return None
        return copy.deepcopy(task)

    async def delete_for_bot(self, user_id: str, bot_id: str) -> None:
        for task in list(self._tasks.values()):
            if task.user_id == user_id and task.bot_id == bot_id:
                self._tasks.pop(task.id, None)
                for child in await self.children(user_id, [task.id]):
                    self._tasks.pop(child.id, None)

    async def children(self, user_id: str, parent_ids: list[str]) -> list[Task]:
        """The work these tasks gave to other bots, oldest first."""
        return [copy.deepcopy(t) for t in self._tasks.values() if t.user_id == user_id and t.parent_id in parent_ids]

    async def list_for_user(
        self, user_id: str, status: str | None = None, limit: int = 50, pinned_too: bool = False
    ) -> list[Task]:
        """The newest. pinned_too = and every pinned one, however old."""
        rows = [
            t
            for t in self._tasks.values()
            if t.user_id == user_id and (status is None or t.status == status)
        ]
        rows.sort(key=lambda t: t.created_at, reverse=True)
        return [copy.deepcopy(t) for i, t in enumerate(rows) if i < limit or (pinned_too and t.pinned)]

    async def list_since(self, user_id: str, since: datetime, limit: int = 500) -> list[Task]:
        """What the user started themselves, newest first."""
        rows = await self.list_for_user(user_id, limit=len(self._tasks))
        return [t for t in rows if t.source == "user" and t.created_at > since][:limit]

    async def reports(self, user_id: str, bot_id: str | None, limit: int = 30) -> list[Task]:
        done = await self.list_for_user(user_id, "done", len(self._tasks))
        rows = [t for t in done if t.bot_id == bot_id and t.goal is not None]
        return sorted(rows, key=lambda t: t.finished_at, reverse=True)[:limit]

    async def pin(self, user_id: str, task_id: str, pinned: bool) -> bool:
        task = self._tasks.get(task_id)
        if task is None or task.user_id != user_id or not task.result:
            return False
        task.pinned = pinned
        return True

    async def add_note(self, user_id: str, task_id: str, note: dict[str, str], from_statuses: Iterable[str], most: int) -> bool:
        """False when the task is over, or has as many notes as it may."""
        task = self._tasks.get(task_id)
        if task is None or task.user_id != user_id or task.status not in tuple(from_statuses) or len(task.notes) >= most:
            return False
        task.notes.append(dict(note))
        task.updated_at = _now()
        return True

    async def transition(
        self, task_id: str, from_statuses: Iterable[str], to: str, *, notes: int | None = None, **fields: Any
    ) -> bool:
        """notes = only while the user has added this many, so one that comes in at the last moment isn't lost."""
        check_fields(fields, TASK_FIELDS)
        task = self._tasks.get(task_id)
        if task is None or task.status not in tuple(from_statuses) or (notes is not None and len(task.notes) != notes):
            return False
        task.status = to
        for key, value in fields.items():
            setattr(task, key, value)
        task.updated_at = _now()
        return True

    async def claim_watching(self, now: datetime, lease: timedelta, limit: int) -> list[Task]:
        due = [t for t in self._tasks.values() if t.status == "watching" and t.check_at and t.check_at <= now]
        for task in due[:limit]:
            task.check_at = now + lease
        return [copy.deepcopy(t) for t in due[:limit]]

    async def update(self, task_id: str, **fields: Any) -> None:
        check_fields(fields, TASK_FIELDS)
        task = self._tasks[task_id]
        for key, value in fields.items():
            setattr(task, key, copy.deepcopy(value))
        task.updated_at = _now()

    async def add_steps(self, task_id: str, specs: list[StepSpec]) -> list[TaskStep]:
        task = self._tasks[task_id]
        start = len(task.steps)
        added = [
            TaskStep(
                id=str(uuid4()),
                task_id=task_id,
                idx=start + i,
                name=spec.name,
                model_tier=spec.model_tier,
                tool=spec.tool,
                arguments=copy.deepcopy(spec.arguments),
            )
            for i, spec in enumerate(specs)
        ]
        task.steps.extend(added)
        task.updated_at = _now()
        return copy.deepcopy(added)

    async def update_step(self, step_id: str, **fields: Any) -> None:
        check_fields(fields, STEP_FIELDS)
        for task in self._tasks.values():
            for step in task.steps:
                if step.id == step_id:
                    for key, value in fields.items():
                        setattr(step, key, value)
                    task.updated_at = _now()
                    return
        raise KeyError(step_id)
