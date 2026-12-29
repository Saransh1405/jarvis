"""A skill: instructions a bot can follow again. With days and a time, or a trigger, it is also a routine."""

from collections.abc import Iterable
from dataclasses import dataclass, field
from datetime import datetime, time, timedelta, timezone
from typing import Any

from jarvis_ai.triggers import describe
from jarvis_ai.user_settings.tz import resolve_zone

DAY_NAMES = ("mon", "tue", "wed", "thu", "fri", "sat", "sun")


@dataclass(frozen=True)
class Skill:
    id: str
    user_id: str
    name: str
    instructions: str
    bot_id: str | None = None  # None = the main bot
    steps: list[str] = field(default_factory=list)  # empty = plan again on every run
    days: list[int] | None = None  # 0 = Monday
    at_time: str | None = None  # HH:MM, the user's time
    skip: list[str] = field(default_factory=list)  # days it doesn't run: "2027-01-26 Republic Day"
    trigger: dict[str, Any] | None = None  # what starts it instead of the clock; see triggers/
    trigger_from: datetime | None = None
    trigger_check_at: datetime | None = None
    trigger_state: dict[str, Any] | None = None  # what it saw last. Only filled in by claim_triggers
    has_address: bool = False  # a private address that starts it was made
    hook_hash: str | None = None  # of the key in that address. Never filled in when read from the database
    hook_last: dict[str, Any] | None = None  # what was sent to it last. The same
    trigger_now: str | None = None  # the part of it the user is shown, such as a price
    shared: bool = False  # every bot can use it. bot_id still says whose routine it is
    files: list[dict[str, Any]] = field(default_factory=list)  # as File.ref. "missing" = deleted since; only filled in by Skills.list
    paused: bool = False
    next_run_at: datetime | None = None
    last_run_at: datetime | None = None
    last_task_id: str | None = None
    last_error: str | None = None
    failures: int = 0
    runs: int = 0
    created_at: datetime | None = None

    @property
    def is_scheduled(self) -> bool:
        return bool(self.days and self.at_time)

    @property
    def is_routine(self) -> bool:
        """It runs by itself, unless it is paused."""
        return self.is_scheduled or self.trigger is not None

    def when(self) -> str:
        """For the model, e.g. "mon, fri at 08:00"."""
        if not self.is_routine:
            return ""
        if self.trigger is not None:
            return describe(self.trigger) + (", paused" if self.paused else "")
        days = "every day" if len(self.days or []) == 7 else ", ".join(DAY_NAMES[d] for d in self.days or [])
        return f"{days} at {self.at_time}{', paused' if self.paused else ''}"


def next_run(days: list[int], at_time: str, tz_name: str, now: datetime, skip: Iterable[str] = ()) -> datetime:
    """The first matching local time after now that isn't on a day to skip."""
    zone = resolve_zone(tz_name)
    clock = time.fromisoformat(at_time)
    today = now.astimezone(zone).date()
    off = {day[:10] for day in skip}
    for ahead in range(8 + 7 * len(off)):
        day = today + timedelta(days=ahead)
        moment = datetime.combine(day, clock, tzinfo=zone).astimezone(timezone.utc)
        if day.weekday() in days and moment > now and day.isoformat() not in off:
            return moment
    raise ValueError("Pick at least one day.")
