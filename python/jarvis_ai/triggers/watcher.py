"""Look for the events that start routines, and start each routine once per event. Looking uses no AI."""

from __future__ import annotations

import asyncio
import logging
from datetime import datetime, timedelta, timezone

from jarvis_ai.billing.plans import PlanLimitError
from jarvis_ai.bots.models import BotUnavailable
from jarvis_ai.jobs.poller import Poller
from jarvis_ai.skills.models import Skill
from jarvis_ai.triggers.base import Found, NotConnected, Source, TriggerError

logger = logging.getLogger(__name__)

EVERY_BROKEN = timedelta(minutes=15)  # until the user connects the app again
GIVE_UP = timedelta(hours=3)  # of failing, then the user is told
LEASE = timedelta(minutes=5)  # another look, should this process die in the middle of one
OVERLAP = timedelta(minutes=15)  # an app may list something a little after it happened
TOO_OLD = timedelta(days=1)  # after a long outage or a full day's limit, older events are left alone
BATCH = 20
STARTS = 10  # in one look
PER_HOUR = 10  # for each routine


def _now() -> datetime:
    return datetime.now(timezone.utc)


class TriggerWatcher(Poller):
    what = "events that start routines"

    def __init__(self, store, *, skills, bots, sources: dict[str, Source]) -> None:
        super().__init__()
        self._store = store
        self._skills = skills
        self._bots = bots
        self._sources = sources

    async def check_due(self, now: datetime | None = None) -> int:
        now = now or _now()
        due = await self._store.claim_triggers(now, LEASE, BATCH)
        results = await asyncio.gather(*(self._check(s, now) for s in due), return_exceptions=True)
        for skill, result in zip(due, results):
            if isinstance(result, Exception):
                logger.error("could not check what starts routine %s", skill.id, exc_info=result)
        return len(due)

    async def _check(self, skill: Skill, now: datetime) -> None:
        source = self._sources[skill.trigger["kind"]]
        bot = await self._bots.resolve(skill.user_id, skill.bot_id)
        if bot.paused:  # what comes in meanwhile is not saved up
            await self._store.drop_events(skill.id)
            await self._store.looked(skill, now, now + source.every)
            return
        since = max(skill.trigger_from, now - TOO_OLD)
        try:
            self._skills.check_allowed(bot, skill.trigger)
            if source.single and await self._store.waiting_events(skill.id, 1):
                found, reached = Found(), skill.trigger_from
            else:
                found = await source.look(
                    skill.user_id, skill.trigger, since, lambda keys: self._store.known_events(skill.id, keys), skill.trigger_state
                )
                reached = since if found.more else max(since, now - OVERLAP)
        except NotConnected as exc:
            await self._stuck(skill, f"{exc} {CARRY_ON}", now)
            return
        except TriggerError as exc:  # it is having a moment, so look again soon
            logger.warning("could not check what starts routine %s: %s", skill.id, exc)
            if now - skill.trigger_from > GIVE_UP:
                await self._stuck(skill, f"{exc} {TRYING}", now)
            else:
                await self._store.looked(skill, skill.trigger_from, now + source.every)
            return
        await self._store.add_events(skill.id, found.match, found.skip, now, found.events)
        if not await self._store.looked(skill, reached, now + source.every, found.state):
            await self._store.drop_events(skill.id)  # the user changed or paused it just now
            return
        if skill.last_error and skill.trigger_check_at is not None and skill.last_error.endswith((CARRY_ON, TRYING)):
            await self._store.update(skill.id, last_error=None)
        await self._start(skill, source, now)

    async def _stuck(self, skill: Skill, text: str, now: datetime) -> None:
        await self._store.looked(skill, skill.trigger_from, now + EVERY_BROKEN)
        if skill.last_error != text:  # said once, not on every look
            await self._store.update(skill.id, last_error=text)
            await self._skills.tell(skill, text, f"stuck:{now.isoformat()}")

    async def _start(self, skill: Skill, source: Source, now: datetime) -> None:
        if gone := await self._store.expire_events(skill.id, now - TOO_OLD):
            await self._store.update(skill.id, last_error=f"Skipped {_count(gone, source.noun)}, after waiting for a day.")
        waiting = await self._store.waiting_events(skill.id, STARTS)
        room = PER_HOUR - await self._store.started_events(skill.id, now - timedelta(hours=1)) if waiting else 0
        for key in waiting:
            if room <= 0:
                await self._store.update(
                    skill.id, last_error=f"It starts at most {PER_HOUR} times an hour. The rest are waiting for their turn."
                )
                return
            try:
                event = await self._store.event(skill.id, key) or await source.read(skill.user_id, key)
            except TriggerError as exc:  # deleted since, or the app is having a moment. It is tried again for a day
                logger.warning("could not read what starts routine %s: %s", skill.id, exc)
                continue
            # Marked before it starts: a crash right here loses one, instead of answering somebody twice.
            if not await self._store.take_event(skill.id, key, now):
                continue
            try:
                await self._skills.run(skill.user_id, skill.id, source="trigger", event=event)
            except (BotUnavailable, PlanLimitError) as exc:  # raised before anything is started
                await self._store.put_back_event(skill.id, key)
                text = f"New {source.noun}s are waiting, for up to a day. {exc}"
                await self._store.update(skill.id, last_error=text)
                await self._skills.tell(skill, text, f"limit:{now.date()}")
                return
            except Exception:
                logger.exception("routine %s could not start", skill.id)
                await self._store.update(skill.id, last_error=f"It couldn’t start for “{event.title}”.")
                return
            room -= 1


CARRY_ON = "Then this routine carries on by itself."
TRYING = "I keep trying, and this routine carries on when it works again."


def _count(n: int, noun: str) -> str:
    return f"{n} {noun}{'' if n == 1 else 's'}"
