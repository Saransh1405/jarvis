"""Read and add events on the user's main Google calendar."""

from datetime import datetime, time, timedelta
from typing import Any

from jarvis_ai.google import calendar_agent
from jarvis_ai.google.service import CALENDAR, GoogleService
from jarvis_ai.user_settings.formatting import format_datetime_local
from jarvis_ai.user_settings.tz import resolve_zone

EVENTS_URL = "https://www.googleapis.com/calendar/v3/calendars/primary/events"
MAX_EVENTS = 50


def parse_time(value: str, tz_name: str, *, end_of_day: bool = False) -> datetime:
    """ISO text to an aware time. Without an offset it is the user's local time."""
    text = value.strip()
    moment = datetime.fromisoformat(text)
    if len(text) == 10 and end_of_day:
        moment += timedelta(days=1)
    return moment if moment.tzinfo else moment.replace(tzinfo=resolve_zone(tz_name))


def local_day(now: datetime, tz_name: str) -> tuple[datetime, datetime]:
    zone = resolve_zone(tz_name)
    day = now.astimezone(zone).date()
    return (
        datetime.combine(day, time.min, tzinfo=zone),
        datetime.combine(day + timedelta(days=1), time.min, tzinfo=zone),
    )


async def list_events(
    google: GoogleService, user_id: str, start: datetime, end: datetime, query: str = ""
) -> list[dict[str, Any]]:
    if google.agent:
        return await calendar_agent.list_events(google, user_id, start, end, query, MAX_EVENTS)
    params: dict[str, Any] = {
        "timeMin": start.isoformat(),
        "timeMax": end.isoformat(),
        "singleEvents": "true",
        "orderBy": "startTime",
        "maxResults": MAX_EVENTS,
    }
    if query:
        params["q"] = query
    data = await google.request(user_id, CALENDAR, "GET", EVENTS_URL, params=params)
    return [e for e in data.get("items", []) if e.get("status") != "cancelled"]


async def create_event(
    google: GoogleService,
    user_id: str,
    *,
    title: str,
    start: datetime,
    end: datetime,
    tz_name: str,
    attendees: list[str],
    location: str = "",
    description: str = "",
) -> dict[str, Any]:
    zone = resolve_zone(tz_name)
    if google.agent:
        return await calendar_agent.create_event(
            google, user_id, title=title, start=start, end=end, zone=zone,
            attendees=attendees, location=location, description=description,
        )
    body: dict[str, Any] = {
        "summary": title,
        "start": {"dateTime": start.astimezone(zone).isoformat(), "timeZone": zone.key},
        "end": {"dateTime": end.astimezone(zone).isoformat(), "timeZone": zone.key},
    }
    if attendees:
        body["attendees"] = [{"email": address} for address in attendees]
    if location:
        body["location"] = location
    if description:
        body["description"] = description
    return await google.request(
        user_id,
        CALENDAR,
        "POST",
        EVENTS_URL,
        params={"sendUpdates": "all" if attendees else "none"},
        json_body=body,
    )


def event_line(event: dict[str, Any], tz_name: str) -> str:
    title = event.get("summary") or "(no title)"
    start, end = event.get("start") or {}, event.get("end") or {}
    if start.get("dateTime"):
        when = format_datetime_local(datetime.fromisoformat(start["dateTime"]), tz_name)
        if end.get("dateTime"):
            when += f" to {format_datetime_local(datetime.fromisoformat(end['dateTime']), tz_name)}"
    else:
        when = f"{start.get('date', '?')}, all day"
    extra = []
    if event.get("location"):
        extra.append(f"at {event['location']}")
    people = [a.get("email", "") for a in event.get("attendees", []) if not a.get("self")]
    if people:
        extra.append("with " + ", ".join(people[:10]))
    return f"{when}: {title}" + (f" ({'; '.join(extra)})" if extra else "")
