"""Where skills are kept."""

from __future__ import annotations

from dataclasses import replace
from datetime import datetime, timezone
from typing import Any
from uuid import uuid4

import asyncpg

from jarvis_ai.skills.models import Skill

FIELDS = frozenset(
    {"name", "instructions", "steps", "days", "at_time", "skip", "paused", "next_run_at", "last_run_at", "last_task_id",
     "last_error", "failures", "runs"}
)


def _check(fields: dict[str, Any]) -> None:
    unknown = set(fields) - FIELDS
    if unknown:
        raise ValueError(f"unknown fields: {sorted(unknown)}")


class InMemorySkillsStore:
    def __init__(self) -> None:
        self._skills: dict[str, Skill] = {}

    async def create(self, user_id: str, bot_id: str | None, **fields: Any) -> Skill:
        _check(fields)
        skill = Skill(id=str(uuid4()), user_id=user_id, bot_id=bot_id, created_at=datetime.now(timezone.utc), **fields)
        self._skills[skill.id] = skill
        return skill

    async def list(self, user_id: str) -> list[Skill]:
        return [s for s in self._skills.values() if s.user_id == user_id]

    async def get(self, user_id: str, skill_id: str) -> Skill | None:
        skill = self._skills.get(skill_id)
        return skill if skill is not None and skill.user_id == user_id else None

    async def update(self, skill_id: str, **fields: Any) -> None:
        _check(fields)
        if skill_id in self._skills:
            self._skills[skill_id] = replace(self._skills[skill_id], **fields)

    async def delete(self, user_id: str, skill_id: str) -> None:
        if await self.get(user_id, skill_id) is not None:
            del self._skills[skill_id]

    async def delete_for_bot(self, user_id: str, bot_id: str) -> None:
        for skill in await self.list(user_id):
            if skill.bot_id == bot_id:
                del self._skills[skill.id]

    async def due(self, now: datetime, limit: int = 50) -> list[Skill]:
        rows = [s for s in self._skills.values() if s.is_routine and not s.paused and s.next_run_at and s.next_run_at <= now]
        return sorted(rows, key=lambda s: s.next_run_at)[:limit]

    async def advance(self, skill: Skill, next_run_at: datetime) -> bool:
        now = self._skills.get(skill.id)
        if now is None or now.paused or now.next_run_at != skill.next_run_at:
            return False
        await self.update(skill.id, next_run_at=next_run_at)
        return True


_COLUMNS = """id::text, user_id, bot_id, name, instructions, steps, days, at_time, skip, paused, next_run_at, last_run_at,
    last_task_id, last_error, failures, runs, created_at"""


class SkillsRepository:
    def __init__(self, pool: asyncpg.Pool) -> None:
        self._pool = pool

    async def create(self, user_id: str, bot_id: str | None, **fields: Any) -> Skill:
        _check(fields)
        names = ["user_id", "bot_id", *fields]
        marks = ", ".join(f"${i}" for i in range(1, len(names) + 1))
        row = await self._pool.fetchrow(
            f"INSERT INTO skills ({', '.join(names)}) VALUES ({marks}) RETURNING {_COLUMNS}",
            user_id,
            bot_id,
            *fields.values(),
        )
        return Skill(**row)

    async def list(self, user_id: str) -> list[Skill]:
        rows = await self._pool.fetch(f"SELECT {_COLUMNS} FROM skills WHERE user_id = $1 ORDER BY created_at", user_id)
        return [Skill(**row) for row in rows]

    async def get(self, user_id: str, skill_id: str) -> Skill | None:
        try:
            row = await self._pool.fetchrow(
                f"SELECT {_COLUMNS} FROM skills WHERE user_id = $1 AND id = $2::uuid", user_id, skill_id
            )
        except asyncpg.DataError:  # not an id at all
            return None
        return Skill(**row) if row is not None else None

    async def update(self, skill_id: str, **fields: Any) -> None:
        _check(fields)
        if not fields:
            return
        changes = ", ".join(f"{name} = ${i}" for i, name in enumerate(fields, start=2))
        await self._pool.execute(
            f"UPDATE skills SET {changes}, updated_at = NOW() WHERE id = $1::uuid", skill_id, *fields.values()
        )

    async def delete(self, user_id: str, skill_id: str) -> None:
        await self._pool.execute("DELETE FROM skills WHERE user_id = $1 AND id = $2::uuid", user_id, skill_id)

    async def delete_for_bot(self, user_id: str, bot_id: str) -> None:
        await self._pool.execute("DELETE FROM skills WHERE user_id = $1 AND bot_id = $2", user_id, bot_id)

    async def due(self, now: datetime, limit: int = 50) -> list[Skill]:
        rows = await self._pool.fetch(
            f"""
            SELECT {_COLUMNS} FROM skills
            WHERE days IS NOT NULL AND NOT paused AND next_run_at <= $1
            ORDER BY next_run_at LIMIT $2
            """,
            now,
            limit,
        )
        return [Skill(**row) for row in rows]

    async def advance(self, skill: Skill, next_run_at: datetime) -> bool:
        """Move on to the next run. False when another worker, or an edit, got there first."""
        found = await self._pool.fetchval(
            """
            UPDATE skills SET next_run_at = $3
            WHERE id = $1::uuid AND next_run_at = $2 AND NOT paused RETURNING 1
            """,
            skill.id,
            skill.next_run_at,
            next_run_at,
        )
        return found is not None
