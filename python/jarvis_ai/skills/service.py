"""Save skills, run them as tasks, and start routines on time."""

from __future__ import annotations

import logging
import secrets
from dataclasses import asdict, replace
from datetime import datetime, timedelta, timezone

from uuid import uuid4

from jarvis_ai.billing.plans import PlanLimitError
from jarvis_ai.bots.models import Bot, BotUnavailable
from jarvis_ai.channels.base import OutboundMessage, report_links
from jarvis_ai.files.service import MAX_ATTACHED as MAX_FILES
from jarvis_ai.policy import rules as policy_rules
from jarvis_ai.skills.models import Skill, next_run
from jarvis_ai.web.dates import parse_day
from jarvis_ai.tasks.models import ACTIVE_STATUSES, StepSpec, Task
from jarvis_ai.tasks.planner import short_title
from jarvis_ai.triggers import Event, NotConnected, Source, TriggerError, build_sources, tidy
from jarvis_ai.triggers.webhook import MAX_WAITING, event_of, hashed

logger = logging.getLogger(__name__)

MAX_SKILLS = 50
MAX_FAILURES = 3  # in a row, then the routine is paused
TOO_LATE = timedelta(hours=6)  # after a long outage, wait for the next run instead
RESULT_LIMIT = 3000
OWN = object()  # run it as the bot it belongs to


class SkillError(Exception):
    """Worded for the user."""


class TooManyCalls(Exception):
    pass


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
    def __init__(self, store, *, bots, billing=None, user_settings=None, notifier=None, google=None, web=None, apps=None, files=None, reports=None) -> None:
        self._store = store
        self._bots = bots
        self._billing = billing
        self._settings = user_settings
        self._notifier = notifier
        self._files = files
        self._reports = reports
        self._sources = build_sources(google, web, store, apps)  # what can start a routine besides the clock
        self.tasks = None  # TaskService; set after both exist, since tasks can use skills too

    # ---------- managing ----------

    async def list(self, user_id: str) -> list[Skill]:
        skills = await self._store.list(user_id)
        if any(s.is_scheduled for s in skills):  # the time zone may have changed since
            zone, now = await self._zone(user_id), _now()
            for i, s in enumerate(skills):
                if s.is_scheduled and s.next_run_at and s.next_run_at > now:
                    right = next_run(s.days, s.at_time, zone, now, s.skip)
                    if right != s.next_run_at and await self._store.advance(s, right):
                        skills[i] = replace(s, next_run_at=right)
        if any(s.files for s in skills):  # the user may have deleted some in Files
            there = await self._files.existing(user_id) if self._files is not None else set()
            skills = [replace(s, files=[f if f["id"] in there else {**f, "missing": True} for f in s.files]) for s in skills]
        return skills

    async def for_bot(self, user_id: str, scope: str | None) -> list[Skill]:
        """Its own, which only it may change."""
        return [s for s in await self._store.list(user_id) if s.bot_id == scope]

    async def usable(self, user_id: str, scope: str | None) -> list[Skill]:
        """Its own, then the ones shared with every bot. Its own counts when both have the same name."""
        skills = await self._store.list(user_id)
        own = [s for s in skills if s.bot_id == scope]
        names = {s.name.casefold() for s in own}
        return [*own, *(s for s in skills if s.shared and s.bot_id != scope and s.name.casefold() not in names)]

    async def find(self, user_id: str, scope: str | None, name: str) -> Skill | None:
        """One of its own."""
        return self._named(await self.for_bot(user_id, scope), name)

    async def find_usable(self, user_id: str, scope: str | None, name: str) -> Skill | None:
        return self._named(await self.usable(user_id, scope), name)

    @staticmethod
    def _named(skills: list[Skill], name: str) -> Skill | None:
        wanted = name.strip().casefold()
        return next((s for s in skills if s.name.casefold() == wanted), None)

    async def files_of(self, user_id: str, skill_id: str | None) -> list[dict]:
        """The files that belong to a skill, as a message names them."""
        skill = await self._store.get(user_id, skill_id) if skill_id else None
        return skill.files if skill is not None else []

    async def file_ids(self, user_id: str, scope: str | None | object = OWN) -> set[str]:
        """Of the files in the skills this bot can use, or in any skill when no bot is given."""
        skills = await self._store.list(user_id) if scope is OWN else await self.usable(user_id, scope)
        return {f["id"] for s in skills for f in s.files}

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
        trigger: dict | None = None,
        paused: bool = False,
        shared: bool = False,
        files: list[str] | None = None,
    ) -> Skill:
        """paused = keep the schedule or trigger but don't start it, which needs no room in the plan yet. files = ids."""
        bot = await self._bots.resolve(user_id, bot_id)
        if len(await self._store.list(user_id)) >= MAX_SKILLS:
            raise SkillError(f"You can have up to {MAX_SKILLS} skills. Delete one to make room.")
        await self._check_name(user_id, bot.scope, name, shared)
        fields = {"name": name, "instructions": instructions, "steps": steps or [], "shared": shared}
        scheduled = bool(days and at_time)
        if trigger:
            fields["trigger"] = trigger = self._tidy_trigger(trigger, scheduled)
            self._allowed(bot, trigger)
        if (scheduled or trigger) and not paused:
            await self._check_room(user_id, trigger)
        if scheduled and paused:
            fields |= {"days": sorted(set(days)), "at_time": at_time, "skip": tidy_days(skip or [])}
        elif scheduled:
            fields |= await self._schedule(user_id, days, at_time, skip or [])
        elif trigger and not paused:
            fields |= await self._listen(user_id, trigger)
        if (scheduled or trigger) and paused:
            fields["paused"] = True
        if files:
            fields["files"] = await self._pick(user_id, files)
        return await self._store.create(user_id, bot.scope, **fields)

    async def update(self, user_id: str, skill_id: str, **fields) -> Skill:
        """days=None removes the schedule, and trigger=None the trigger. Setting one replaces the other."""
        skill = await self._require(user_id, skill_id)
        if "name" in fields or "shared" in fields:
            await self._check_name(user_id, skill.bot_id, fields.get("name", skill.name), fields.get("shared", skill.shared), skill.id)
        if "files" in fields:
            fields["files"] = await self._pick(user_id, fields["files"], skill.files)
        new_days, new_trigger = bool(fields.get("days")), fields.pop("trigger", skill.trigger)
        days, at_time = fields.pop("days", skill.days), fields.pop("at_time", skill.at_time)
        skip = tidy_days(fields.pop("skip", None) or []) if "skip" in fields else skill.skip
        paused = fields.get("paused", skill.paused)
        if new_trigger is not None and new_trigger != skill.trigger:
            new_trigger = self._tidy_trigger(new_trigger, new_days)
        elif new_days:
            new_trigger = None
        if new_trigger is not None:
            days, at_time, skip = None, None, []
        fields["trigger"] = new_trigger
        if new_trigger != skill.trigger:
            fields["trigger_state"] = None
        if skill.has_address and (new_trigger or {}).get("kind") != "webhook":
            fields |= {"hook_hash": None, "hook_last": None}
        scheduled, listening = bool(days and at_time), False
        if new_trigger is not None and (new_trigger != skill.trigger or (skill.paused and not paused)):
            self._allowed(await self._bots.resolve(user_id, skill.bot_id), new_trigger)
        if not (scheduled or new_trigger):
            fields |= {"days": None, "at_time": None, "skip": [], "next_run_at": None, "paused": False, "failures": 0, "last_error": None}
        elif not paused:
            starting = skill.paused or not skill.is_routine
            if starting:
                await self._check_room(user_id, new_trigger, skill.id)
                fields |= {"failures": 0, "last_error": None}
            if new_trigger is not None:
                fields |= {"days": None, "at_time": None, "skip": [], "next_run_at": None}
                if listening := starting or new_trigger != skill.trigger:
                    fields |= await self._listen(user_id, new_trigger) | {"last_error": None}
            elif skill.paused or not skill.is_scheduled or (days, at_time, skip) != (skill.days, skill.at_time, skill.skip):
                fields |= await self._schedule(user_id, days, at_time, skip)
        else:
            fields |= {"days": days, "at_time": at_time, "skip": skip, "next_run_at": None}
        await self._store.update(skill.id, **fields)
        if listening:  # what was waiting came in under the old settings
            await self._store.drop_events(skill.id)
        return await self._require(user_id, skill_id)

    async def delete(self, user_id: str, skill_id: str) -> None:
        await self._store.delete(user_id, (await self._require(user_id, skill_id)).id)

    async def new_address(self, user_id: str, skill_id: str) -> str:
        """The key of a private address that starts the routine. Shown only now; an older one stops working."""
        skill = await self._require(user_id, skill_id)
        if skill.trigger is None or skill.trigger["kind"] != "webhook":
            raise SkillError("Only a routine that another app starts has an address. Change what starts it first.")
        key = secrets.token_urlsafe(32)
        await self._store.update(skill.id, hook_hash=hashed(key))
        return key

    async def received(self, key: str, body: bytes, content_type: str = "", delivery: str = "") -> bool:
        """Another app called an address. True when that starts the routine, which happens in the worker.
        delivery = the caller's own id of this call: the same one twice counts once. Raises LookupError or TooManyCalls."""
        skill = await self._store.by_address(hashed(key))
        if skill is None:
            raise LookupError("no such address")
        event = event_of(body, content_type)
        if event is None:
            return False
        if skill.paused or (await self._bots.resolve(skill.user_id, skill.bot_id)).paused:
            await self._store.update(skill.id, hook_last=asdict(event))  # to try the routine on
            return False
        if len(await self._store.waiting_events(skill.id, MAX_WAITING)) >= MAX_WAITING:
            raise TooManyCalls
        now, event_key = _now(), hashed(delivery) if delivery else uuid4().hex
        await self._store.add_events(skill.id, [event_key], [], now, {event_key: event})
        await self._store.update(skill.id, hook_last=asdict(event), trigger_check_at=now)
        return True

    async def _require(self, user_id: str, skill_id: str) -> Skill:
        skill = await self._store.get(user_id, skill_id)
        if skill is None:
            raise LookupError("skill not found")
        return skill

    async def _pick(self, user_id: str, ids: list[str], had: list[dict] | None = None) -> list[dict]:
        """What to keep about these files. had = the ones already in the skill, which may be deleted by now."""
        before = {f["id"]: f for f in had or []}
        ids = list(dict.fromkeys(ids))
        if len(ids) > MAX_FILES:
            raise SkillError(f"A skill can have up to {MAX_FILES} files.")
        new = [i for i in ids if i not in before]
        if new and self._files is None:
            raise SkillError("Files aren’t set up on this server yet.")
        found = {row.id: row.ref for row in await self._files.pick(user_id, new)} if new else {}
        if new:
            await self._files.keep(user_id, new)
        return [before.get(i) or found[i] for i in ids]

    async def _check_name(self, user_id: str, scope: str | None, name: str, shared: bool = False, own_id: str = "") -> None:
        for other in await self._store.list(user_id):
            if other.id == own_id or other.name.casefold() != name.strip().casefold():
                continue
            if other.bot_id == scope:
                raise SkillError(f"This bot already has a skill called “{other.name}”.")
            if shared and other.shared:
                raise SkillError(f"Every bot can already use a skill called “{other.name}”. Give this one another name.")

    async def _check_room(self, user_id: str, trigger: dict | None = None, own_id: str = "") -> None:
        active = [s for s in await self._store.list(user_id) if s.is_routine and not s.paused and s.id != own_id]
        source = self._sources[trigger["kind"]] if trigger else None
        if source and source.most and sum(s.trigger is not None and s.trigger["kind"] == trigger["kind"] for s in active) >= source.most:
            raise SkillError(f"Up to {source.most} routines can start from a {source.noun} at a time. Turn one off first.")
        if self._billing is not None:
            await self._billing.check_routines(user_id, len(active))

    async def _schedule(self, user_id: str, days: list[int], at_time: str, skip: list[str]) -> dict:
        days, skip = sorted(set(days)), tidy_days(skip)
        when = next_run(days, at_time, await self._zone(user_id), _now(), skip)
        return {"days": days, "at_time": at_time, "skip": skip, "next_run_at": when}

    @staticmethod
    def _tidy_trigger(trigger: dict, scheduled: bool) -> dict:
        if scheduled:
            raise SkillError("A routine runs at a set time or when something happens, not both. Make a second one for the other.")
        try:
            return tidy(trigger)
        except TriggerError as exc:
            raise SkillError(str(exc)) from None

    def check_allowed(self, bot: Bot, trigger: dict) -> None:
        """What starts a bot is shown to it, so it must be something the bot may see. Raises NotConnected."""
        source = self._sources[trigger["kind"]]
        if source.tool and policy_rules.choice(bot.rules, source.tool) == policy_rules.NEVER:
            raise NotConnected(f"{bot.name} {source.denied}")

    def _allowed(self, bot: Bot, trigger: dict) -> None:
        try:
            self.check_allowed(bot, trigger)
        except TriggerError as exc:
            raise SkillError(str(exc)) from None

    async def _listen(self, user_id: str, trigger: dict) -> dict:
        """Start with what happens from now on."""
        try:
            state = await self._sources[trigger["kind"]].start(user_id, trigger)
        except TriggerError as exc:
            raise SkillError(str(exc)) from None
        now = _now()
        return {"trigger_from": now, "trigger_check_at": now, "trigger_state": state}

    async def _zone(self, user_id: str) -> str:
        return (await self._settings.get(user_id)).timezone or "UTC" if self._settings is not None else "UTC"

    # ---------- running ----------

    @property
    def sources(self) -> dict[str, Source]:
        return self._sources

    async def run(
        self, user_id: str, skill_id: str, source: str = "skill", event: Event | None = None, *, scope: str | None | object = OWN
    ) -> Task:
        """event = what started it. scope = the bot that does it, with its own permissions. Another bot than the skill's needs a shared skill.
        Raises LookupError, SkillError, BotUnavailable or PlanLimitError."""
        skill = await self._require(user_id, skill_id)
        own = scope is OWN or scope == skill.bot_id
        if not own and not skill.shared:
            raise LookupError("skill not found")
        does = skill.bot_id if own else scope
        if skill.is_routine and skill.paused:
            source = "try"  # the user is still judging it, so it doesn't count as told
        if skill.trigger is not None and event is None:
            event = await self._sample(skill, does)
        task = await self.tasks.create(
            user_id,
            skill.instructions,
            bot_id=does,
            source=source,
            title=short_title(f"{skill.name}: {event.title}") if event else skill.name,
            input=event.text if event else None,
            steps=[StepSpec(name=name) for name in skill.steps],
            skill_id=skill.id,
        )
        if own:  # the rest is about the routine, which is only its own bot's
            await self._store.update(skill.id, last_run_at=_now(), last_task_id=task.id, last_error=None, runs=skill.runs + 1)
        return task

    async def _sample(self, skill: Skill, scope: str | None) -> Event:
        """Started by hand, it works on the newest one that fits."""
        source = self._sources[skill.trigger["kind"]]
        self._allowed(await self._bots.resolve(skill.user_id, scope), skill.trigger)
        try:
            event = await source.latest(skill.user_id, skill.trigger, skill.id)
        except TriggerError as exc:
            raise SkillError(str(exc)) from None
        if event is None:
            raise SkillError(f"No {source.noun} like that came in the last 30 days, so there’s nothing to run it on. Check what starts it, or wait for one.")
        return event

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
            await self.tell(skill, "The days off you gave me have all passed. Add the next ones in Skills.", f"skip:{max(skill.skip)[:10]}")
        last = await self.tasks.get(skill.user_id, skill.last_task_id) if skill.last_task_id else None
        if last is not None and last.status in ACTIVE_STATUSES:
            why = "Skipped, because the last run is still waiting for your OK." if last.status == "waiting" else (
                "Skipped, because the last run hasn’t finished."
            )
            await self._store.update(skill.id, last_error=why)
            await self.tell(skill, why, f"skip:{last.id}")
            return False
        try:
            await self.run(skill.user_id, skill.id, source="routine")
        except (BotUnavailable, PlanLimitError) as exc:
            await self._store.update(skill.id, last_error=f"Skipped. {exc}")
            await self.tell(skill, f"Skipped. {exc}", f"limit:{now.date()}")
            return False
        return True

    async def settled(self, task: Task) -> None:
        """A routine's task finished, stopped, or needs the user."""
        skill = await self._store.get(task.user_id, task.skill_id) if task.skill_id else None
        if skill is None:
            return
        if task.status == "done":
            # With a trigger, several run side by side, and last_error may be about the emails still waiting.
            await self._store.update(skill.id, failures=0, **({} if skill.trigger else {"last_error": None}))
            text = task.result or "Done."
            text = text if len(text) <= RESULT_LIMIT else text[:RESULT_LIMIT].rstrip() + "… Open Tasks to read the rest."
            text += await self._report_links(task)
            await self.tell(skill, text, f"{task.id}:done", rich=True, task=task, files=await self._made_by(task))
        elif task.status == "waiting":
            waiting = task.waiting_step()
            ask = (waiting.ask or {}).get("tool_name", "something") if waiting else "something"
            why = (waiting.ask or {}).get("reason") if waiting else ""
            await self.tell(
                skill,
                f"I need your OK to {ask.replace('_', ' ')}. {f'{why} ' if why else ''}Open Tasks to see it.",
                f"{task.id}:{waiting.action_id if waiting else ''}",
                task=task,
            )
        elif task.status == "failed":
            failures = skill.failures + 1
            fields = {"failures": failures, "last_error": task.error or "It stopped."}
            text = f"It stopped: {task.error or 'something went wrong.'}"
            if failures >= MAX_FAILURES and not skill.paused:
                fields |= {"paused": True, "next_run_at": None}
                text += f"\nIt has failed {failures} times in a row, so I’ve paused it. Turn it back on in Skills."
            await self._store.update(skill.id, **fields)
            await self.tell(skill, text, f"{task.id}:failed:{failures}", task=task)

    async def _made_by(self, task: Task) -> list:
        """The files it made, for a channel that can send them."""
        if self._files is None or self._notifier is None:
            return []
        try:
            return (await self._files.for_tasks(task.user_id, [task.id])).get(task.id, [])
        except Exception:
            logger.exception("could not look up the files of task %s", task.id)
            return []

    async def _report_links(self, task: Task) -> str:
        """Where to open the live reports it brought up to date."""
        if self._reports is None or self._notifier is None:
            return ""
        try:
            return report_links((await self._reports.for_tasks(task.user_id, [task.id])).get(task.id, []))
        except Exception:
            logger.exception("could not look up the reports of task %s", task.id)
            return ""

    async def tell(self, skill: Skill, text: str, key: str, rich: bool = False, task: Task | None = None, files: list | None = None) -> None:
        if self._notifier is None:
            return
        try:  # the user chose this time, so quiet hours don't apply
            await self._notifier.notify(
                skill.user_id,
                "routine",
                OutboundMessage(text=f"{task.title if task and task.input else skill.name}\n{text}", format="rich" if rich else "plain", files=files or []),
                dedupe_key=f"routine:{skill.id}:{key}",
                bypass_quiet_hours=True,
                ref_id=task.id if task else skill.last_task_id,
            )
        except Exception:
            logger.exception("could not tell the user about routine %s", skill.id)

    # ---------- for the model ----------

    async def prompt(self, user_id: str, scope: str | None) -> str:
        skills = await self.usable(user_id, scope)
        if not skills:
            return ""
        lines = [
            f"- {s.name}" + (f" (runs {s.when()})" if s.is_routine and s.bot_id == scope else "")
            + (f" (comes with {', '.join(f'“{f['name']}”' for f in s.files)})" if s.files else "")
            for s in skills
        ]
        return (
            "Skills the user has taught you. When a request matches one, call use_skill first and follow it:\n"
            + "\n".join(lines)
        )
