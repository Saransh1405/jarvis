"""Postgres task store."""

import json
from collections.abc import Iterable
from datetime import datetime, timedelta
from decimal import Decimal
from typing import Any

import asyncpg

from jarvis_ai.tasks.memory import STEP_FIELDS, TASK_FIELDS, check_fields
from jarvis_ai.tasks.models import StepSpec, Task, TaskStep

_JSON_FIELDS = frozenset({"sources", "ask", "arguments", "goal"})

_TASK_COLUMNS = """
    id::text, user_id, bot_id, title, request, source, status, result, error, sources,
    created_at, updated_at, started_at, finished_at, skill_id, goal, input, notes, notes_read, pinned,
    parent_id::text, said, limit_inr
"""
_STEP_COLUMNS = """
    id::text, task_id::text, idx, name, model_tier, tool, arguments, status, output, calls,
    input_tokens, output_tokens, cost_usd, action_id, ask, started_at, finished_at
"""


def _json(value: Any) -> Any:
    if isinstance(value, str):
        return json.loads(value)
    return value


def _set_clause(fields: dict[str, Any], start: int) -> tuple[str, list[Any]]:
    parts: list[str] = []
    values: list[Any] = []
    for offset, (key, value) in enumerate(fields.items()):
        n = start + offset
        if key in _JSON_FIELDS:
            parts.append(f"{key} = ${n}::jsonb")
            values.append(None if value is None else json.dumps(value))
        else:
            parts.append(f"{key} = ${n}")
            values.append(value)
    return ", ".join(parts), values


def _task(row: asyncpg.Record, steps: list[TaskStep]) -> Task:
    return Task(
        id=row["id"],
        user_id=row["user_id"],
        bot_id=row["bot_id"],
        title=row["title"],
        request=row["request"],
        source=row["source"],
        skill_id=row["skill_id"],
        input=row["input"],
        status=row["status"],
        result=row["result"],
        error=row["error"],
        sources=list(_json(row["sources"]) or []),
        created_at=row["created_at"],
        updated_at=row["updated_at"],
        started_at=row["started_at"],
        finished_at=row["finished_at"],
        goal=_json(row["goal"]),
        notes=list(_json(row["notes"]) or []),
        notes_read=row["notes_read"],
        pinned=row["pinned"],
        parent_id=row["parent_id"],
        said=row["said"],
        limit_inr=row["limit_inr"],
        steps=steps,
    )


def _step(row: asyncpg.Record) -> TaskStep:
    return TaskStep(
        id=row["id"],
        task_id=row["task_id"],
        idx=row["idx"],
        name=row["name"],
        model_tier=row["model_tier"],
        tool=row["tool"],
        arguments=_json(row["arguments"]),
        status=row["status"],
        output=row["output"],
        calls=row["calls"],
        input_tokens=row["input_tokens"],
        output_tokens=row["output_tokens"],
        cost_usd=row["cost_usd"],
        action_id=row["action_id"],
        ask=_json(row["ask"]),
        started_at=row["started_at"],
        finished_at=row["finished_at"],
    )


class TasksRepository:
    def __init__(self, pool: asyncpg.Pool) -> None:
        self._pool = pool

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
        row = await self._pool.fetchrow(
            f"""
            INSERT INTO tasks (user_id, title, request, bot_id, source, skill_id, input, id, parent_id, said, limit_inr)
            VALUES ($1, $2, $3, $4, $5, $6, $7, COALESCE($8::uuid, gen_random_uuid()), $9::uuid, $10, $11)
            RETURNING {_TASK_COLUMNS}
            """,
            user_id,
            title,
            request,
            bot_id,
            source,
            skill_id,
            input,
            id,
            parent_id,
            said,
            limit_inr,
        )
        assert row is not None
        return _task(row, [])

    async def get(self, user_id: str, task_id: str) -> Task | None:
        try:
            row = await self._pool.fetchrow(
                f"SELECT {_TASK_COLUMNS} FROM tasks WHERE id = $1::uuid AND user_id = $2",
                task_id,
                user_id,
            )
        except asyncpg.DataError:
            return None
        if row is None:
            return None
        steps = await self._steps_for([task_id])
        return _task(row, steps.get(task_id, []))

    async def delete_for_bot(self, user_id: str, bot_id: str) -> None:
        async with self._pool.acquire() as conn, conn.transaction():
            await conn.execute(
                """
                DELETE FROM pending_actions
                WHERE user_id = $1 AND task_id IN (
                    SELECT id::text FROM tasks WHERE user_id = $1 AND (
                        bot_id = $2 OR parent_id IN (SELECT id FROM tasks WHERE user_id = $1 AND bot_id = $2)
                    )
                )
                """,
                user_id,
                bot_id,
            )
            await conn.execute("DELETE FROM tasks WHERE user_id = $1 AND bot_id = $2", user_id, bot_id)

    async def children(self, user_id: str, parent_ids: list[str]) -> list[Task]:
        """The work these tasks gave to other bots, oldest first."""
        if not parent_ids:
            return []
        rows = await self._pool.fetch(
            f"SELECT {_TASK_COLUMNS} FROM tasks WHERE user_id = $1 AND parent_id = ANY($2::uuid[]) ORDER BY created_at", user_id, parent_ids
        )
        steps = await self._steps_for([r["id"] for r in rows])
        return [_task(r, steps.get(r["id"], [])) for r in rows]

    async def list_for_user(
        self, user_id: str, status: str | None = None, limit: int = 50, pinned_too: bool = False
    ) -> list[Task]:
        """The newest. pinned_too = and every pinned one, however old."""
        rows = await self._pool.fetch(
            f"""
            SELECT {_TASK_COLUMNS} FROM tasks
            WHERE user_id = $1 AND ($2::text IS NULL OR status = $2) AND (($4 AND pinned) OR id IN (
                SELECT id FROM tasks WHERE user_id = $1 AND ($2::text IS NULL OR status = $2)
                ORDER BY created_at DESC LIMIT $3
            ))
            ORDER BY created_at DESC
            """,
            user_id,
            status,
            limit,
            pinned_too,
        )
        steps = await self._steps_for([r["id"] for r in rows])
        return [_task(r, steps.get(r["id"], [])) for r in rows]

    async def list_since(self, user_id: str, since: datetime, limit: int = 500) -> list[Task]:
        """What the user started themselves, newest first, without its steps."""
        rows = await self._pool.fetch(
            f"SELECT {_TASK_COLUMNS} FROM tasks WHERE user_id = $1 AND source = 'user' AND created_at > $2 ORDER BY created_at DESC LIMIT $3",
            user_id,
            since,
            limit,
        )
        return [_task(r, []) for r in rows]

    async def reports(self, user_id: str, bot_id: str | None, limit: int = 30) -> list[Task]:
        """Finished open-ended tasks, newest first, without their steps."""
        rows = await self._pool.fetch(
            f"""
            SELECT {_TASK_COLUMNS} FROM tasks
            WHERE user_id = $1 AND bot_id IS NOT DISTINCT FROM $2 AND status = 'done' AND goal IS NOT NULL
            ORDER BY finished_at DESC LIMIT $3
            """,
            user_id,
            bot_id,
            limit,
        )
        return [_task(r, []) for r in rows]

    async def _steps_for(self, task_ids: list[str]) -> dict[str, list[TaskStep]]:
        if not task_ids:
            return {}
        rows = await self._pool.fetch(
            f"""
            SELECT {_STEP_COLUMNS} FROM task_steps
            WHERE task_id = ANY($1::uuid[])
            ORDER BY task_id, idx
            """,
            task_ids,
        )
        out: dict[str, list[TaskStep]] = {}
        for row in rows:
            out.setdefault(row["task_id"], []).append(_step(row))
        return out

    async def pin(self, user_id: str, task_id: str, pinned: bool) -> bool:
        """Keep what it wrote at the top of Files. It leaves updated_at alone, because the task itself hasn't moved."""
        result = await self._pool.execute(
            "UPDATE tasks SET pinned = $3 WHERE id::text = $1 AND user_id = $2 AND result <> ''", task_id, user_id, pinned
        )
        return result.endswith(" 1")

    async def add_note(self, user_id: str, task_id: str, note: dict[str, str], from_statuses: Iterable[str], most: int) -> bool:
        """False when the task is over, or has as many notes as it may."""
        result = await self._pool.execute(
            """
            UPDATE tasks SET notes = notes || $3::jsonb, updated_at = NOW()
            WHERE id = $1::uuid AND user_id = $2 AND status = ANY($4::text[]) AND jsonb_array_length(notes) < $5
            """,
            task_id,
            user_id,
            json.dumps([note]),
            list(from_statuses),
            most,
        )
        return result.endswith(" 1")

    async def transition(
        self, task_id: str, from_statuses: Iterable[str], to: str, *, notes: int | None = None, **fields: Any
    ) -> bool:
        """notes = only while the user has added this many, so one that comes in at the last moment isn't lost."""
        check_fields(fields, TASK_FIELDS)
        clause, values = _set_clause(fields, 5)
        extra = f", {clause}" if clause else ""
        result = await self._pool.execute(
            f"""
            UPDATE tasks SET status = $3, updated_at = NOW(){extra}
            WHERE id = $1::uuid AND status = ANY($2::text[]) AND ($4::int IS NULL OR jsonb_array_length(notes) = $4)
            """,
            task_id,
            list(from_statuses),
            to,
            notes,
            *values,
        )
        return result.endswith(" 1")

    async def claim_watching(self, now: datetime, lease: timedelta, limit: int) -> list[Task]:
        """Sleeping tasks that are due a look, put off by `lease` so no other worker takes them too."""
        rows = await self._pool.fetch(
            f"""
            UPDATE tasks SET check_at = $2
            WHERE id IN (
                SELECT id FROM tasks WHERE status = 'watching' AND check_at <= $1
                ORDER BY check_at LIMIT $3
                FOR UPDATE SKIP LOCKED
            )
            RETURNING {_TASK_COLUMNS}
            """,
            now,
            now + lease,
            limit,
        )
        steps = await self._steps_for([r["id"] for r in rows])
        return [_task(r, steps.get(r["id"], [])) for r in rows]

    async def update(self, task_id: str, **fields: Any) -> None:
        check_fields(fields, TASK_FIELDS)
        if not fields:
            return
        clause, values = _set_clause(fields, 2)
        await self._pool.execute(
            f"UPDATE tasks SET {clause}, updated_at = NOW() WHERE id = $1::uuid",
            task_id,
            *values,
        )

    async def add_steps(self, task_id: str, specs: list[StepSpec]) -> list[TaskStep]:
        async with self._pool.acquire() as conn, conn.transaction():
            start = await conn.fetchval(
                "SELECT COALESCE(MAX(idx) + 1, 0) FROM task_steps WHERE task_id = $1::uuid",
                task_id,
            )
            added: list[TaskStep] = []
            for i, spec in enumerate(specs):
                row = await conn.fetchrow(
                    f"""
                    INSERT INTO task_steps (task_id, idx, name, model_tier, tool, arguments)
                    VALUES ($1::uuid, $2, $3, $4, $5, $6::jsonb)
                    RETURNING {_STEP_COLUMNS}
                    """,
                    task_id,
                    start + i,
                    spec.name,
                    spec.model_tier,
                    spec.tool,
                    None if spec.arguments is None else json.dumps(spec.arguments),
                )
                added.append(_step(row))
            await conn.execute("UPDATE tasks SET updated_at = NOW() WHERE id = $1::uuid", task_id)
        return added

    async def update_step(self, step_id: str, **fields: Any) -> None:
        check_fields(fields, STEP_FIELDS)
        if not fields:
            return
        clause, values = _set_clause(fields, 2)
        async with self._pool.acquire() as conn, conn.transaction():
            task_id = await conn.fetchval(
                f"UPDATE task_steps SET {clause} WHERE id = $1::uuid RETURNING task_id",
                step_id,
                *values,
            )
            if task_id is None:
                raise KeyError(step_id)
            await conn.execute("UPDATE tasks SET updated_at = NOW() WHERE id = $1", task_id)
