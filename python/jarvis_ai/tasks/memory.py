"""In-memory task store for tests and running without a database."""

import copy
from collections.abc import Iterable
from datetime import datetime, timedelta, timezone
from typing import Any
from uuid import uuid4

from jarvis_ai.tasks.models import StepSpec, Task, TaskStep

TASK_FIELDS = frozenset({"title", "result", "error", "sources", "started_at", "finished_at", "status", "check_at", "goal"})
STEP_FIELDS = frozenset(
    {
        "status",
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
    ) -> Task:
        now = _now()
        task = Task(
            id=str(uuid4()),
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
                del self._tasks[task.id]

    async def list_for_user(
        self, user_id: str, status: str | None = None, limit: int = 50
    ) -> list[Task]:
        rows = [
            t
            for t in self._tasks.values()
            if t.user_id == user_id and (status is None or t.status == status)
        ]
        rows.sort(key=lambda t: t.created_at, reverse=True)
        return [copy.deepcopy(t) for t in rows[:limit]]

    async def reports(self, user_id: str, bot_id: str | None, limit: int = 30) -> list[Task]:
        done = await self.list_for_user(user_id, "done", len(self._tasks))
        rows = [t for t in done if t.bot_id == bot_id and t.goal is not None]
        return sorted(rows, key=lambda t: t.finished_at, reverse=True)[:limit]

    async def transition(
        self, task_id: str, from_statuses: Iterable[str], to: str, **fields: Any
    ) -> bool:
        check_fields(fields, TASK_FIELDS)
        task = self._tasks.get(task_id)
        if task is None or task.status not in tuple(from_statuses):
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
