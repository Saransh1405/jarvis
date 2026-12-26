"""Save skills, run them as tasks, and start routines on time."""

from __future__ import annotations

import logging
from dataclasses import replace
from datetime import datetime, timedelta, timezone

from jarvis_ai.billing.plans import PlanLimitError
from jarvis_ai.bots.models import BotUnavailable
from jarvis_ai.channels.base import OutboundMessage
from jarvis_ai.skills.models import Skill, next_run
from jarvis_ai.web.dates import parse_day
from jarvis_ai.tasks.models import ACTIVE_STATUSES, StepSpec, Task

logger = logging.getLogger(__name__)

MAX_SKILLS = 50
MAX_FAILURES = 3  # in a row, then the routine is paused
TOO_LATE = timedelta(hours=6)  # after a long outage, wait for the next run instead
RESULT_LIMIT = 3000


class SkillError(Exception):
    """Worded for the user."""


def tidy_days(skip: list[str]) -> list[str]:
    """One entry per real day, in order. Raises SkillError."""
    days: dict[str, str] = {}
    for entry in skip:
        text = " ".join(entry.split())[:80]
        if parse_day(text) is None:
            raise SkillError(f"“{text}” isn’t a day I understand. Write it like 2027-01-26.")
        days[text[:10]] = text
    return [days[day] for day in sorted(days)]


def _now() -> datetime:
    return datetime.now(timezone.utc)


class Skills:
    def __init__(self, store, *, bots, billing=None, user_settings=None, notifier=None) -> None:
        self._store = store
        self._bots = bots
        self._billing = billing
        self._settings = user_settings
        self._notifier = notifier
        self.tasks = None  # TaskService; set after both exist, since tasks can use skills too

    # ---------- managing ----------

    async def list(self, user_id: str) -> list[Skill]:
        skills = await self._store.list(user_id)
        if any(s.is_routine for s in skills):  # the time zone may have changed since
            zone, now = await self._zone(user_id), _now()
            for i, s in enumerate(skills):
                if s.is_routine and s.next_run_at and s.next_run_at > now:
                    right = next_run(s.days, s.at_time, zone, now, s.skip)
                    if right != s.next_run_at and await self._store.advance(s, right):
                        skills[i] = replace(s, next_run_at=right)
        return skills

    async def for_bot(self, user_id: str, scope: str | None) -> list[Skill]:
        return [s for s in await self._store.list(user_id) if s.bot_id == scope]

    async def find(self, user_id: str, scope: str | None, name: str) -> Skill | None:
        wanted = name.strip().casefold()
        return next((s for s in await self.for_bot(user_id, scope) if s.name.casefold() == wanted), None)

    async def create(
        self,
        user_id: str,
        bot_id: str | None,
        *,
        name: str,
        instructions: str,
        steps: list[str] | None = None,
        days: list[int] | None = None,
        at_time: str | None = None,
        skip: list[str] | None = None,
        paused: bool = False,
    ) -> Skill:
        """paused = keep the schedule but don't start it, which needs no room in the plan yet."""
        scope = (await self._bots.resolve(user_id, bot_id)).scope
        if len(await self._store.list(user_id)) >= MAX_SKILLS:
            raise SkillError(f"You can have up to {MAX_SKILLS} skills. Delete one to make room.")
        await self._check_name(user_id, scope, name)
        fields = {"name": name, "instructions": instructions, "steps": steps or []}
        if days and at_time and paused:
            fields |= {"days": sorted(set(days)), "at_time": at_time, "skip": tidy_days(skip or []), "paused": True}
        elif days and at_time:
            await self._check_room(user_id)
            fields |= await self._schedule(user_id, days, at_time, skip or [])
        return await self._store.create(user_id, scope, **fields)

    async def update(self, user_id: str, skill_id: str, **fields) -> Skill:
        """days=None removes the schedule."""
        skill = await self._require(user_id, skill_id)
        if "name" in fields:
            await self._check_name(user_id, skill.bot_id, fields["name"], skill.id)
        days, at_time = fields.pop("days", skill.days), fields.pop("at_time", skill.at_time)
        skip = tidy_days(fields.pop("skip", None) or []) if "skip" in fields else skill.skip
        paused = fields.get("paused", skill.paused)
        if not (days and at_time):
            fields |= {"days": None, "at_time": None, "skip": [], "next_run_at": None, "paused": False, "failures": 0, "last_error": None}
        elif not paused:
            if skill.paused or not skill.is_routine:
                await self._check_room(user_id, skill.id)
                fields |= {"failures": 0, "last_error": None}
            if skill.paused or (days, at_time, skip) != (skill.days, skill.at_time, skill.skip):
                fields |= await self._schedule(user_id, days, at_time, skip)
        else:
            fields |= {"days": days, "at_time": at_time, "skip": skip, "next_run_at": None}
        await self._store.update(skill.id, **fields)
        return await self._require(user_id, skill_id)

    async def delete(self, user_id: str, skill_id: str) -> None:
        await self._store.delete(user_id, (await self._require(user_id, skill_id)).id)

    async def _require(self, user_id: str, skill_id: str) -> Skill:
        skill = await self._store.get(user_id, skill_id)
        if skill is None:
            raise LookupError("skill not found")
        return skill

    async def _check_name(self, user_id: str, scope: str | None, name: str, own_id: str = "") -> None:
        other = await self.find(user_id, scope, name)
        if other is not None and other.id != own_id:
            raise SkillError(f"This bot already has a skill called “{other.name}”.")

    async def _check_room(self, user_id: str, own_id: str = "") -> None:
        if self._billing is None:
            return
        active = [s for s in await self._store.list(user_id) if s.is_routine and not s.paused and s.id != own_id]
        await self._billing.check_routines(user_id, len(active))

    async def _schedule(self, user_id: str, days: list[int], at_time: str, skip: list[str]) -> dict:
        days, skip = sorted(set(days)), tidy_days(skip)
        when = next_run(days, at_time, await self._zone(user_id), _now(), skip)
        return {"days": days, "at_time": at_time, "skip": skip, "next_run_at": when}

    async def _zone(self, user_id: str) -> str:
        return (await self._settings.get(user_id)).timezone or "UTC" if self._settings is not None else "UTC"

    # ---------- running ----------

    async def run(self, user_id: str, skill_id: str, source: str = "skill") -> Task:
        """Raises LookupError, BotUnavailable or PlanLimitError."""
        skill = await self._require(user_id, skill_id)
        if skill.is_routine and skill.paused:
            source = "try"  # the user is still judging it, so it doesn't count as told
        task = await self.tasks.create(
            user_id,
            skill.instructions,
            bot_id=skill.bot_id,
            source=source,
            title=skill.name,
            steps=[StepSpec(name=name) for name in skill.steps],
            skill_id=skill.id,
        )
        await self._store.update(skill.id, last_run_at=_now(), last_task_id=task.id, last_error=None, runs=skill.runs + 1)
        return task

    async def fire_due(self, now: datetime | None = None) -> int:
        """Start every routine whose time has come. Called often by the job worker."""
        now = now or _now()
        started = 0
        for skill in await self._store.due(now):
            try:
                started += await self._fire(skill, now)
            except Exception:  # one broken routine must not hold up the others
                logger.exception("routine %s could not start", skill.id)
                await self._store.update(skill.id, last_error="It couldn’t start. I’ll try again next time.")
        return started

    async def _fire(self, skill: Skill, now: datetime) -> bool:
        # Move the schedule on first: a crash then skips one run instead of doing it twice.
        zone = await self._zone(skill.user_id)
        if not await self._store.advance(skill, next_run(skill.days, skill.at_time, zone, now, skill.skip)):
            return False
        if next_run(skill.days, skill.at_time, zone, skill.next_run_at - timedelta(seconds=1), skill.skip) != skill.next_run_at:
            return False  # the user changed time zone since this was planned
        if now - skill.next_run_at > TOO_LATE:
            await self._store.update(skill.id, last_error="Skipped once, because Jarvis was offline at that time.")
            return False
        if (await self._bots.resolve(skill.user_id, skill.bot_id)).paused:
            await self._store.update(skill.id, last_error="Skipped, because its bot is paused.")
            return False
        if skill.skip and max(skill.skip)[:10] < now.date().isoformat():  # told once per list
            await self._tell(skill, "The days off you gave me have all passed. Add the next ones in Skills.", f"skip:{max(skill.skip)[:10]}")
        last = await self.tasks.get(skill.user_id, skill.last_task_id) if skill.last_task_id else None
        if last is not None and last.status in ACTIVE_STATUSES:
            why = "Skipped, because the last run is still waiting for your OK." if last.status == "waiting" else (
                "Skipped, because the last run hasn’t finished."
            )
            await self._store.update(skill.id, last_error=why)
            await self._tell(skill, why, f"skip:{last.id}")
            return False
        try:
            await self.run(skill.user_id, skill.id, source="routine")
        except (BotUnavailable, PlanLimitError) as exc:
            await self._store.update(skill.id, last_error=f"Skipped. {exc}")
            await self._tell(skill, f"Skipped. {exc}", f"limit:{now.date()}")
            return False
        return True

    async def settled(self, task: Task) -> None:
        """A routine's task finished, stopped, or needs the user."""
        skill = await self._store.get(task.user_id, task.skill_id) if task.skill_id else None
        if skill is None:
            return
        if task.status == "done":
            await self._store.update(skill.id, failures=0, last_error=None)
            text = task.result or "Done."
            text = text if len(text) <= RESULT_LIMIT else text[:RESULT_LIMIT].rstrip() + "… Open Tasks to read the rest."
            await self._tell(skill, text, f"{task.id}:done", rich=True)
        elif task.status == "waiting":
            waiting = task.waiting_step()
            ask = (waiting.ask or {}).get("tool_name", "something") if waiting else "something"
            await self._tell(
                skill,
                f"I need your OK to {ask.replace('_', ' ')}. Open Tasks to see it.",
                f"{task.id}:{waiting.action_id if waiting else ''}",
            )
        elif task.status == "failed":
            failures = skill.failures + 1
            fields = {"failures": failures, "last_error": task.error or "It stopped."}
            text = f"It stopped: {task.error or 'something went wrong.'}"
            if failures >= MAX_FAILURES and not skill.paused:
                fields |= {"paused": True, "next_run_at": None}
                text += f"\nIt has failed {failures} times in a row, so I’ve paused it. Turn it back on in Skills."
            await self._store.update(skill.id, **fields)
            await self._tell(skill, text, f"{task.id}:failed:{failures}")

    async def _tell(self, skill: Skill, text: str, key: str, rich: bool = False) -> None:
        if self._notifier is None:
            return
        try:  # the user chose this time, so quiet hours don't apply
            await self._notifier.notify(
                skill.user_id,
                "routine",
                OutboundMessage(text=f"{skill.name}\n{text}", format="rich" if rich else "plain"),
                dedupe_key=f"routine:{skill.id}:{key}",
                bypass_quiet_hours=True,
                ref_id=skill.last_task_id,
            )
        except Exception:
            logger.exception("could not tell the user about routine %s", skill.id)

    # ---------- for the model ----------

    async def prompt(self, user_id: str, scope: str | None) -> str:
        skills = await self.for_bot(user_id, scope)
        if not skills:
            return ""
        lines = [f"- {s.name}" + (f" (runs {s.when()})" if s.is_routine else "") for s in skills]
        return (
            "Skills the user has taught you. When a request matches one, call use_skill first and follow it:\n"
            + "\n".join(lines)
        )
