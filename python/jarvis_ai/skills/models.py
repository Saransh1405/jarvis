"""A skill: instructions a bot can follow again. With days and a time it is also a routine."""

from dataclasses import dataclass, field
from datetime import datetime, time, timedelta, timezone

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
    paused: bool = False
    next_run_at: datetime | None = None
    last_run_at: datetime | None = None
    last_task_id: str | None = None
    last_error: str | None = None
    failures: int = 0
    runs: int = 0
    created_at: datetime | None = None

    @property
    def is_routine(self) -> bool:
        return bool(self.days and self.at_time)

    def when(self) -> str:
        """For the model, e.g. "mon, fri at 08:00"."""
        if not self.is_routine:
            return ""
        days = "every day" if len(self.days or []) == 7 else ", ".join(DAY_NAMES[d] for d in self.days or [])
        return f"{days} at {self.at_time}{', paused' if self.paused else ''}"


def next_run(days: list[int], at_time: str, tz_name: str, now: datetime) -> datetime:
    """The first matching local time after now."""
    zone = resolve_zone(tz_name)
    clock = time.fromisoformat(at_time)
    today = now.astimezone(zone).date()
    for ahead in range(8):
        day = today + timedelta(days=ahead)
        moment = datetime.combine(day, clock, tzinfo=zone).astimezone(timezone.utc)
        if day.weekday() in days and moment > now:
            return moment
    raise ValueError("Pick at least one day.")
