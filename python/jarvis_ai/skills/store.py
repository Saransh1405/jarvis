"""Where skills are kept."""

from __future__ import annotations

import json
from collections.abc import Iterable
from dataclasses import asdict, replace
from datetime import datetime, timedelta, timezone
from typing import TYPE_CHECKING, Any
from uuid import uuid4

import asyncpg

from jarvis_ai.skills.models import Skill
from jarvis_ai.triggers.base import Event

if TYPE_CHECKING:
    from jarvis_ai.triggers.github import Happened

KEEP_GITHUB = timedelta(days=7)

FIELDS = frozenset(
    {"name", "instructions", "steps", "days", "at_time", "skip", "paused", "next_run_at", "last_run_at", "last_task_id",
     "last_error", "failures", "runs", "trigger", "trigger_from", "trigger_check_at", "trigger_state",
     "hook_hash", "hook_last", "shared", "files"}
)


_JSON = ("trigger", "trigger_state", "hook_last", "files")
# A routine runs with its own bot's permissions, so when that bot goes, only the instructions stay.
_BY_HAND: dict[str, Any] = {
    "days": None, "at_time": None, "skip": [], "paused": False, "next_run_at": None, "last_task_id": None, "last_error": None, "failures": 0,
    "trigger": None, "trigger_from": None, "trigger_check_at": None, "trigger_state": None, "hook_hash": None, "hook_last": None,
}


def _with_now(fields: dict[str, Any]) -> dict[str, Any]:
    """With what Postgres works out for itself."""
    now = {"trigger_now": (fields["trigger_state"] or {}).get("now")} if "trigger_state" in fields else {}
    return {**fields, **now, **({"has_address": fields["hook_hash"] is not None} if "hook_hash" in fields else {})}


def _check(fields: dict[str, Any]) -> None:
    unknown = set(fields) - FIELDS
    if unknown:
        raise ValueError(f"unknown fields: {sorted(unknown)}")


class InMemorySkillsStore:
    def __init__(self) -> None:
        self._skills: dict[str, Skill] = {}
        self._events: dict[tuple[str, str], tuple[str, datetime, datetime | None]] = {}  # (skill, key) -> (status, found, started)
        self._kept: dict[tuple[str, str], Event] = {}
        self._github: dict[str, Happened] = {}

    async def create(self, user_id: str, bot_id: str | None, **fields: Any) -> Skill:
        _check(fields)
        skill = Skill(id=str(uuid4()), user_id=user_id, bot_id=bot_id, created_at=datetime.now(timezone.utc), **_with_now(fields))
        self._skills[skill.id] = skill
        return skill

    async def list(self, user_id: str) -> list[Skill]:
        return [s for s in self._skills.values() if s.user_id == user_id]

    async def get(self, user_id: str, skill_id: str) -> Skill | None:
        skill = self._skills.get(skill_id)
        return skill if skill is not None and skill.user_id == user_id else None

    async def by_address(self, hook_hash: str) -> Skill | None:
        return next((s for s in self._skills.values() if s.hook_hash == hook_hash), None)

    async def last_call(self, skill_id: str) -> Event | None:
        last = self._skills[skill_id].hook_last
        return Event(**last) if last is not None else None

    async def add_github(self, one: Happened) -> bool:
        """Keep it when a routine watches for such a thing there, also one that is off, to try it on. False = nobody does."""
        now = datetime.now(timezone.utc)
        self._github = {k: x for k, x in self._github.items() if x.at > now - KEEP_GITHUB}
        wanted = any(
            s.trigger and s.trigger["kind"] == "github" and s.trigger["watch"] == one.watch and s.trigger["repo"].lower() in ("", one.repo.lower())
            for s in self._skills.values()
        )
        if wanted:
            self._github.setdefault(one.key, replace(one, at=now))
        return wanted

    async def list_github(
        self, watch: str, repo: str, since: datetime, until: datetime, installations: list[int] | None = None, limit: int = 1000
    ) -> list[Happened]:
        """Oldest first. repo "" = any. installations None = any, which is only for asking whether there is anything at all."""
        return sorted((
            x for x in self._github.values()
            if x.watch == watch and repo.lower() in ("", x.repo.lower()) and since <= x.at <= until and (installations is None or x.installation in installations)
        ), key=lambda x: x.at)[:limit]

    async def update(self, skill_id: str, **fields: Any) -> None:
        _check(fields)
        if skill_id in self._skills:
            self._skills[skill_id] = replace(self._skills[skill_id], **_with_now(fields))

    async def delete(self, user_id: str, skill_id: str) -> None:
        if await self.get(user_id, skill_id) is not None:
            del self._skills[skill_id]

    async def delete_for_bot(self, user_id: str, bot_id: str) -> None:
        """The shared ones go to the main bot, since other bots use them."""
        mains = {s.name.casefold() for s in await self.list(user_id) if s.bot_id is None}
        for skill in await self.list(user_id):
            if skill.bot_id == bot_id and skill.shared:
                name = f"{skill.name[:71]} (shared)" if skill.name.casefold() in mains else skill.name
                self._skills[skill.id] = replace(skill, bot_id=None, name=name, trigger_now=None, has_address=False, **_BY_HAND)
            elif skill.bot_id == bot_id:
                del self._skills[skill.id]

    async def due(self, now: datetime, limit: int = 50) -> list[Skill]:
        rows = [s for s in self._skills.values() if s.is_scheduled and not s.paused and s.next_run_at and s.next_run_at <= now]
        return sorted(rows, key=lambda s: s.next_run_at)[:limit]

    async def advance(self, skill: Skill, next_run_at: datetime) -> bool:
        now = self._skills.get(skill.id)
        if now is None or now.paused or now.next_run_at != skill.next_run_at:
            return False
        await self.update(skill.id, next_run_at=next_run_at)
        return True

    async def claim_triggers(self, now: datetime, lease: timedelta, limit: int) -> list[Skill]:
        due = [s for s in self._skills.values() if s.trigger and not s.paused and s.trigger_check_at and s.trigger_check_at <= now][:limit]
        for skill in due:
            await self.update(skill.id, trigger_check_at=now + lease)
        return due

    async def looked(self, skill: Skill, reached: datetime, next_look: datetime, state: dict[str, Any] | None = None) -> bool:
        now = self._skills.get(skill.id)
        if now is None or now.paused or (now.trigger, now.trigger_from) != (skill.trigger, skill.trigger_from):
            return False
        await self.update(skill.id, trigger_from=reached, trigger_check_at=next_look, **({"trigger_state": state} if state is not None else {}))
        return True

    async def known_events(self, skill_id: str, keys: Iterable[str]) -> set[str]:
        return {k for k in keys if (skill_id, k) in self._events}

    async def add_events(
        self, skill_id: str, match: list[str], skip: list[str], now: datetime, events: dict[str, Event] | None = None
    ) -> None:
        self._kept |= {(skill_id, key): event for key, event in (events or {}).items()}
        for status, keys in (("waiting", match), ("skipped", skip)):
            for key in keys:
                self._events.setdefault((skill_id, key), (status, now, None))

    async def event(self, skill_id: str, key: str) -> Event | None:
        return self._kept.get((skill_id, key))

    async def waiting_events(self, skill_id: str, limit: int) -> list[str]:
        return [k for (s, k), e in self._events.items() if s == skill_id and e[0] == "waiting"][:limit]

    async def started_events(self, skill_id: str, since: datetime) -> int:
        return sum(s == skill_id and e[2] is not None and e[2] > since for (s, _), e in self._events.items())

    async def take_event(self, skill_id: str, key: str, now: datetime) -> bool:
        event = self._events.get((skill_id, key))
        if event is None or event[0] != "waiting":
            return False
        self._events[skill_id, key] = ("started", event[1], now)
        return True

    async def put_back_event(self, skill_id: str, key: str) -> None:
        self._events[skill_id, key] = ("waiting", self._events[skill_id, key][1], None)

    async def drop_events(self, skill_id: str) -> None:
        await self.expire_events(skill_id, datetime.max.replace(tzinfo=timezone.utc))

    async def expire_events(self, skill_id: str, before: datetime) -> int:
        old = [i for i, e in self._events.items() if i[0] == skill_id and e[0] == "waiting" and e[1] < before]
        for i in old:
            self._events[i] = ("skipped", self._events[i][1], None)
        return len(old)


_COLUMNS = """id::text, user_id, bot_id, name, instructions, steps, days, at_time, skip, paused, next_run_at, last_run_at,
    last_task_id, last_error, failures, runs, created_at, trigger, trigger_from, trigger_check_at, trigger_state->>'now' AS trigger_now,
    hook_hash IS NOT NULL AS has_address, shared, files"""
KEEP_EVENTS = timedelta(days=30)


def _skill(row: asyncpg.Record) -> Skill:
    return Skill(**{**row, **{k: json.loads(row[k]) for k in _JSON if isinstance(row.get(k), str)}})


def _values(fields: dict[str, Any]) -> list[Any]:
    return [json.dumps(v) if k in _JSON and v is not None else v for k, v in fields.items()]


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
            *_values(fields),
        )
        return _skill(row)

    async def list(self, user_id: str) -> list[Skill]:
        rows = await self._pool.fetch(f"SELECT {_COLUMNS} FROM skills WHERE user_id = $1 ORDER BY created_at", user_id)
        return [_skill(row) for row in rows]

    async def get(self, user_id: str, skill_id: str) -> Skill | None:
        try:
            row = await self._pool.fetchrow(
                f"SELECT {_COLUMNS} FROM skills WHERE user_id = $1 AND id = $2::uuid", user_id, skill_id
            )
        except asyncpg.DataError:  # not an id at all
            return None
        return _skill(row) if row is not None else None

    async def by_address(self, hook_hash: str) -> Skill | None:
        row = await self._pool.fetchrow(f"SELECT {_COLUMNS} FROM skills WHERE hook_hash = $1", hook_hash)
        return _skill(row) if row is not None else None

    async def last_call(self, skill_id: str) -> Event | None:
        last = await self._pool.fetchval("SELECT hook_last FROM skills WHERE id = $1::uuid", skill_id)
        return Event(**(json.loads(last) if isinstance(last, str) else last)) if last is not None else None

    async def update(self, skill_id: str, **fields: Any) -> None:
        _check(fields)
        if not fields:
            return
        changes = ", ".join(f"{name} = ${i}" for i, name in enumerate(fields, start=2))
        await self._pool.execute(
            f"UPDATE skills SET {changes}, updated_at = NOW() WHERE id = $1::uuid", skill_id, *_values(fields)
        )

    async def delete(self, user_id: str, skill_id: str) -> None:
        await self._pool.execute("DELETE FROM skills WHERE user_id = $1 AND id = $2::uuid", user_id, skill_id)

    async def delete_for_bot(self, user_id: str, bot_id: str) -> None:
        """The shared ones go to the main bot, since other bots use them."""
        changes = ", ".join(f"{name} = ${i}" for i, name in enumerate(_BY_HAND, start=3))
        async with self._pool.acquire() as conn, conn.transaction():
            await conn.execute(
                f"""
                UPDATE skills s SET bot_id = NULL, updated_at = NOW(), {changes}, name = CASE WHEN EXISTS (
                    SELECT 1 FROM skills o WHERE o.user_id = $1 AND o.bot_id IS NULL AND lower(o.name) = lower(s.name)
                ) THEN left(s.name, 71) || ' (shared)' ELSE s.name END
                WHERE s.user_id = $1 AND s.bot_id = $2 AND s.shared
                """,
                user_id, bot_id, *_BY_HAND.values(),
            )
            await conn.execute("DELETE FROM skills WHERE user_id = $1 AND bot_id = $2", user_id, bot_id)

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
        return [_skill(row) for row in rows]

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

    async def add_github(self, one: Happened) -> bool:
        await self._pool.execute("DELETE FROM github_events WHERE at < $1", datetime.now(timezone.utc) - KEEP_GITHUB)
        wanted = await self._pool.fetchval(
            """
            SELECT 1 FROM skills WHERE trigger ->> 'kind' = 'github' AND trigger ->> 'watch' = $1
                AND lower(trigger ->> 'repo') IN ('', lower($2)) LIMIT 1
            """,
            one.watch, one.repo,
        )
        if wanted is None:
            return False
        await self._pool.execute(
            """
            INSERT INTO github_events (key, watch, installation, repo, facts, event) VALUES ($1, $2, $3, $4, $5::jsonb, $6::jsonb)
            ON CONFLICT DO NOTHING
            """,
            one.key, one.watch, one.installation, one.repo, json.dumps(one.facts), json.dumps(asdict(one.event)),
        )
        return True

    async def list_github(
        self, watch: str, repo: str, since: datetime, until: datetime, installations: list[int] | None = None, limit: int = 1000
    ) -> list[Happened]:
        from jarvis_ai.triggers.github import Happened

        rows = await self._pool.fetch(
            """
            SELECT key, watch, installation, repo, facts, event, at FROM github_events
            WHERE watch = $1 AND ($2 = '' OR lower(repo) = lower($2)) AND at >= $3 AND at <= $4
                AND ($5::bigint[] IS NULL OR installation = ANY($5)) ORDER BY at LIMIT $6
            """,
            watch, repo, since, until, installations, limit,
        )
        read = lambda raw: json.loads(raw) if isinstance(raw, str) else raw  # noqa: E731
        return [Happened(**{**dict(r), "facts": read(r["facts"]), "event": Event(**read(r["event"]))}) for r in rows]

    async def claim_triggers(self, now: datetime, lease: timedelta, limit: int) -> list[Skill]:
        """Routines that are due a look, put off by `lease` so no other worker takes them too."""
        rows = await self._pool.fetch(
            f"""
            UPDATE skills SET trigger_check_at = $2
            WHERE id IN (
                SELECT id FROM skills WHERE trigger IS NOT NULL AND NOT paused AND trigger_check_at <= $1
                ORDER BY trigger_check_at LIMIT $3
                FOR UPDATE SKIP LOCKED
            )
            RETURNING {_COLUMNS}, trigger_state
            """,
            now,
            now + lease,
            limit,
        )
        return [_skill(row) for row in rows]

    async def looked(self, skill: Skill, reached: datetime, next_look: datetime, state: dict[str, Any] | None = None) -> bool:
        """Everything up to `reached` is dealt with. state = what it saw, None = as before. False when the user changed or paused it meanwhile."""
        found = await self._pool.fetchval(
            """
            UPDATE skills SET trigger_from = $3, trigger_check_at = $4, trigger_state = COALESCE($6::jsonb, trigger_state)
            WHERE id = $1::uuid AND trigger_from = $2 AND trigger = $5::jsonb AND NOT paused RETURNING 1
            """,
            skill.id,
            skill.trigger_from,
            reached,
            next_look,
            json.dumps(skill.trigger),
            None if state is None else json.dumps(state),
        )
        return found is not None

    async def known_events(self, skill_id: str, keys: Iterable[str]) -> set[str]:
        rows = await self._pool.fetch(
            "SELECT key FROM trigger_events WHERE skill_id = $1::uuid AND key = ANY($2::text[])", skill_id, list(keys)
        )
        return {row["key"] for row in rows}

    async def add_events(
        self, skill_id: str, match: list[str], skip: list[str], now: datetime, events: dict[str, Event] | None = None
    ) -> None:
        """In this order, so they start in it too. Also forgets the ones too old to be found again, and what was in the ones dealt with."""
        kept = {key: json.dumps(asdict(event)) for key, event in (events or {}).items()}
        rows = [(skill_id, key, status, now + timedelta(microseconds=i), kept.get(key)) for i, (key, status) in enumerate(
            [*((k, "waiting") for k in match), *((k, "skipped") for k in skip)]
        )]
        if not rows:
            return
        async with self._pool.acquire() as conn, conn.transaction():
            await conn.execute(
                "DELETE FROM trigger_events WHERE skill_id = $1::uuid AND status <> 'waiting' AND found_at < $2", skill_id, now - KEEP_EVENTS
            )
            await conn.execute(
                "UPDATE trigger_events SET event = NULL WHERE skill_id = $1::uuid AND status <> 'waiting' AND event IS NOT NULL", skill_id
            )
            await conn.executemany(
                "INSERT INTO trigger_events (skill_id, key, status, found_at, event) VALUES ($1::uuid, $2, $3, $4, $5::jsonb) ON CONFLICT DO NOTHING",
                rows,
            )

    async def event(self, skill_id: str, key: str) -> Event | None:
        """What was kept of it, if it can't be read again."""
        kept = await self._pool.fetchval("SELECT event FROM trigger_events WHERE skill_id = $1::uuid AND key = $2", skill_id, key)
        return Event(**(json.loads(kept) if isinstance(kept, str) else kept)) if kept is not None else None

    async def waiting_events(self, skill_id: str, limit: int) -> list[str]:
        rows = await self._pool.fetch(
            "SELECT key FROM trigger_events WHERE skill_id = $1::uuid AND status = 'waiting' ORDER BY found_at LIMIT $2", skill_id, limit
        )
        return [row["key"] for row in rows]

    async def started_events(self, skill_id: str, since: datetime) -> int:
        return await self._pool.fetchval(
            "SELECT count(*) FROM trigger_events WHERE skill_id = $1::uuid AND started_at > $2", skill_id, since
        )

    async def take_event(self, skill_id: str, key: str, now: datetime) -> bool:
        found = await self._pool.fetchval(
            """
            UPDATE trigger_events SET status = 'started', started_at = $3
            WHERE skill_id = $1::uuid AND key = $2 AND status = 'waiting' RETURNING 1
            """,
            skill_id,
            key,
            now,
        )
        return found is not None

    async def put_back_event(self, skill_id: str, key: str) -> None:
        await self._pool.execute(
            "UPDATE trigger_events SET status = 'waiting', started_at = NULL WHERE skill_id = $1::uuid AND key = $2", skill_id, key
        )

    async def drop_events(self, skill_id: str) -> None:
        """The ones still waiting won't start anything."""
        await self._pool.execute(
            "UPDATE trigger_events SET status = 'skipped' WHERE skill_id = $1::uuid AND status = 'waiting'", skill_id
        )

    async def expire_events(self, skill_id: str, before: datetime) -> int:
        rows = await self._pool.fetch(
            "UPDATE trigger_events SET status = 'skipped' WHERE skill_id = $1::uuid AND status = 'waiting' AND found_at < $2 RETURNING 1",
            skill_id,
            before,
        )
        return len(rows)
