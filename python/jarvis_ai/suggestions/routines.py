"""Find what the user asks for again and again, on the same day or every day. No model needed."""

from __future__ import annotations

from datetime import datetime, timedelta
from statistics import median

from jarvis_ai.tasks.models import Task
from jarvis_ai.tasks.report import stems
from jarvis_ai.user_settings.tz import resolve_zone

LOOK_BACK = timedelta(days=35)
STILL = timedelta(days=8)  # asked this recently, or the habit has ended
WEEKLY, DAILY = 3, 4  # different days it was asked on
MAX_INSTRUCTIONS = 2000
DAYS = ("Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday")


def alike(a: str, b: str) -> bool:
    if " ".join(a.split()).casefold() == " ".join(b.split()).casefold():
        return True
    one, two = stems(a), stems(b)
    return min(len(one), len(two)) >= 2 and len(one & two) >= 0.7 * len(one | two)


def _rhythm(times: list[datetime], now: datetime) -> tuple[list[int], str] | None:
    """(days, words for them), for the times in the user's zone."""
    dates = {t.date() for t in times}
    weekdays = {d.weekday() for d in dates}
    if len(weekdays) == 1 and len(dates) >= WEEKLY:
        day = weekdays.pop()
        return [day], f"every {DAYS[day]}"
    lately = {d for d in dates if now.date() - d <= STILL}
    if len(lately) >= DAILY:
        return ([0, 1, 2, 3, 4], "every weekday") if max(d.weekday() for d in lately) < 5 else ([0, 1, 2, 3, 4, 5, 6], "every day")
    return None


def repeated(tasks: list[Task], known: list[tuple[str | None, str]], zone: str, now: datetime) -> dict | None:
    """The first request worth a routine, as fields of a suggestion.
    known = (bot, words) of the routines and skills there are, and of what was offered before."""
    local = now.astimezone(resolve_zone(zone))
    mine = sorted(
        (t for t in tasks if t.source == "user" and t.skill_id is None and t.status != "cancelled" and now - t.created_at < LOOK_BACK),
        key=lambda t: t.created_at, reverse=True,
    )
    for i, newest in enumerate(mine):
        if now - newest.created_at > STILL:
            return None
        if len(newest.request) > MAX_INSTRUCTIONS or any(newest.bot_id == b and alike(newest.request, text) for b, text in known):
            continue
        same = [t for t in mine[i:] if t.bot_id == newest.bot_id and alike(t.request, newest.request)]
        times = [t.created_at.astimezone(local.tzinfo) for t in same]
        found = _rhythm(times, local)
        if found is None:
            continue
        days, words = found
        minute = int(median(t.hour * 60 + t.minute for t in times)) // 15 * 15
        at = f"{minute // 60:02}:{minute % 60:02}"
        return {
            "topic": "routine", "key": f"routine:{newest.id}", "bot_id": newest.bot_id, "title": newest.title[:80].replace("\n", " "),
            "text": f"You asked for this on {len({t.date() for t in times})} days lately. I could do it by itself {words} at {at}.",
            "request": newest.request, "days": days, "at_time": at,
        }
    return None
