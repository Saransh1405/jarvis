"""Calendar through Google's agent server. calendar.py calls these when the server is set to use them."""

from datetime import datetime
from typing import Any
from zoneinfo import ZoneInfo

from jarvis_ai.google import mcp
from jarvis_ai.google.service import CALENDAR, GoogleService


async def list_events(
    google: GoogleService, user_id: str, start: datetime, end: datetime, query: str, limit: int
) -> list[dict[str, Any]]:
    args: dict[str, Any] = {"startTime": start.isoformat(), "endTime": end.isoformat(), "orderBy": "startTime", "pageSize": limit}
    if query:
        args["fullText"] = query
    found = await mcp.call(google, user_id, CALENDAR, "calendar", "list_events", args)
    return [e for e in found.get("events") or [] if e.get("status") != "cancelled"]


async def create_event(
    google: GoogleService,
    user_id: str,
    *,
    title: str,
    start: datetime,
    end: datetime,
    zone: ZoneInfo,
    attendees: list[str],
    location: str,
    description: str,
) -> dict[str, Any]:
    args: dict[str, Any] = {
        "summary": title,
        "startTime": start.astimezone(zone).isoformat(),
        "endTime": end.astimezone(zone).isoformat(),
        "timeZone": zone.key,
        "notificationLevel": "ALL" if attendees else "NONE",
    }
    if attendees:
        args["attendeeEmails"] = attendees
    if location:
        args["location"] = location
    if description:
        args["description"] = description
    # With people to invite, create_calendar_event always asks the user on these servers. Without, Google does not ask.
    made = await mcp.call(google, user_id, CALENDAR, "calendar", "create_event", args, writes=True, approved=bool(attendees))
    made.setdefault("summary", title)
    made.setdefault("start", {"dateTime": args["startTime"]})
    made.setdefault("end", {"dateTime": args["endTime"]})
    return made
