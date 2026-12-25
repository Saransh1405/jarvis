"""Calendar and Gmail tools. Reading runs at once; sending and inviting always ask first."""

from collections.abc import Awaitable, Callable
from datetime import datetime, timedelta, timezone
from functools import wraps
from typing import Any

from jarvis_ai.google import calendar, gmail
from jarvis_ai.google.service import GoogleError
from jarvis_ai.policy.policy import Tier
from jarvis_ai.tools.base import Tool
from jarvis_ai.tools.context import ToolContext
from jarvis_ai.tools.outside import outside_text

WAIT_DAYS, MAX_WAIT_DAYS = 7, 30

Handler = Callable[[dict[str, Any], ToolContext], Awaitable[str]]


def _google_tool(handler: Handler) -> Handler:
    @wraps(handler)
    async def run(args: dict[str, Any], ctx: ToolContext) -> str:
        if not ctx.user_id:
            return "Error: user identity is required to use Google."
        if ctx.google is None:
            return "Error: Google is not set up on this server."
        try:
            return await handler(args, ctx)
        except GoogleError as exc:
            return f"Error: {exc}"

    return run


def _text(args: dict[str, Any], key: str) -> str:
    return str(args.get(key) or "").strip()


@_google_tool
async def _list_events(args: dict[str, Any], ctx: ToolContext) -> str:
    start, end = calendar.local_day(datetime.now(timezone.utc), ctx.timezone)
    try:
        if _text(args, "start"):
            start = calendar.parse_time(_text(args, "start"), ctx.timezone)
            end = start + timedelta(days=1)
        if _text(args, "end"):
            end = calendar.parse_time(_text(args, "end"), ctx.timezone, end_of_day=True)
    except ValueError:
        return "Error: start and end must be ISO-8601 dates or times."
    if end <= start:
        return "Error: end must be after start."
    events = await calendar.list_events(ctx.google, ctx.user_id, start, end, _text(args, "query"))
    if not events:
        return "No events in that time."
    lines = "\n".join(f"- {calendar.event_line(e, ctx.timezone)}" for e in events)
    if len(events) >= calendar.MAX_EVENTS:
        lines += f"\n(Only the first {calendar.MAX_EVENTS} are shown.)"
    return outside_text(lines)


@_google_tool
async def _create_event(args: dict[str, Any], ctx: ToolContext) -> str:
    title = _text(args, "title")
    if not title:
        return "Error: the event needs a title."
    try:
        start = calendar.parse_time(_text(args, "start"), ctx.timezone)
        end = calendar.parse_time(_text(args, "end"), ctx.timezone)
    except ValueError:
        return "Error: start and end must be ISO-8601 times."
    if end <= start:
        return "Error: end must be after start."
    try:
        attendees = gmail.clean_addresses(args.get("attendees") or [])
    except ValueError as exc:
        return f"Error: {exc}"
    event = await calendar.create_event(
        ctx.google,
        ctx.user_id,
        title=title,
        start=start,
        end=end,
        tz_name=ctx.timezone,
        attendees=attendees,
        location=_text(args, "location"),
        description=_text(args, "description"),
    )
    invited = f" Invites sent to {', '.join(attendees)}." if attendees else ""
    return f"Added to your calendar: {calendar.event_line(event, ctx.timezone)}.{invited}"


@_google_tool
async def _search_email(args: dict[str, Any], ctx: ToolContext) -> str:
    try:
        limit = min(max(int(args.get("limit") or 10), 1), 25)
    except (TypeError, ValueError):
        limit = 10
    found = await gmail.search(ctx.google, ctx.user_id, _text(args, "query"), limit)
    if not found:
        return "No emails match."
    return outside_text(
        "\n".join(
            f"- [{m['id']}] {m['date']} | {m['from']} | {m['subject']} | {m['snippet']}" for m in found
        )
    )


@_google_tool
async def _read_email(args: dict[str, Any], ctx: ToolContext) -> str:
    mail = await gmail.read(ctx.google, ctx.user_id, _text(args, "message_id"))
    lines = [
        f"From: {mail['from']}",
        f"To: {mail['to']}",
        f"Date: {mail['date']}",
        f"Subject: {mail['subject']}",
    ]
    if mail["attachments"]:
        lines.append(f"Attachments (not opened): {', '.join(mail['attachments'])}")
    lines += ["", mail["body"] or "(no text)"]
    if mail["cut"]:
        lines.append("(The rest of this long email is not shown.)")
    return outside_text("\n".join(lines))


@_google_tool
async def _send_email(args: dict[str, Any], ctx: ToolContext) -> str:
    try:
        to = gmail.clean_addresses(args.get("to") or [])
    except ValueError as exc:
        return f"Error: {exc}"
    body = str(args.get("body") or "").strip()
    if not to or not body:
        return "Error: the email needs a recipient and a body."
    await gmail.send(
        ctx.google,
        ctx.user_id,
        to=to,
        subject=_text(args, "subject"),
        body=body,
        reply_to_message_id=_text(args, "reply_to_message_id"),
    )
    return f"Email sent to {', '.join(to)}."


@_google_tool
async def _wait_for_reply(args: dict[str, Any], ctx: ToolContext) -> str:
    if not ctx.task_id:
        return "Error: only a background task can wait. Ask the user to start this in Tasks."
    try:
        senders = gmail.clean_addresses(args.get("from") or [])
    except ValueError as exc:
        return f"Error: {exc}"
    if not senders:
        return "Error: say whose reply to wait for."
    try:
        days = min(max(int(args.get("days") or WAIT_DAYS), 1), MAX_WAIT_DAYS)
    except (TypeError, ValueError):
        days = WAIT_DAYS
    status = await ctx.google.status(ctx.user_id)
    if status["status"] != "active" or not status["gmail"]:
        return "Error: Gmail isn’t connected. Connect Google in Apps."
    ctx.wait = {"from": senders, "days": days}
    return f"Waiting for a reply from {' or '.join(senders)}, for up to {days} days. Stop here; the task carries on when it comes."


def _object(properties: dict[str, Any], required: list[str]) -> dict[str, Any]:
    return {"type": "object", "properties": properties, "required": required}


def _string(description: str) -> dict[str, str]:
    return {"type": "string", "description": description}


def wait_tool() -> Tool:
    """Only for background tasks: a chat can't sleep."""
    return Tool(
        name="wait_for_reply",
        description=(
            "Pause the task until someone answers by email, even for days. Use this, never search_email, whenever the "
            "user wants something to happen when a person replies or responds. When the reply comes, the user is told, "
            "shown the reply, and the task moves to 'Needs you', all automatically: never add a step or reminder for "
            "that. Anything else the user wants done with the reply, such as answering it or summing it up, does need its "
            "own step after this one, without a tool; those steps run once the reply is here."
        ),
        tier=Tier.SAFE,
        parameters=_object(
            {
                "from": {"type": "array", "items": {"type": "string"},
                         "description": "Email addresses. The first of them to reply ends the wait."},
                "days": {"type": "integer", "description": f"Longest wait, 1 to {MAX_WAIT_DAYS}. Default {WAIT_DAYS}."},
            },
            ["from"],
        ),
        async_run=_wait_for_reply,
    )


def google_tools() -> list[Tool]:
    addresses = {"type": "array", "items": {"type": "string"}}
    return [
        Tool(
            name="list_calendar_events",
            description="List events on the user's Google Calendar. Leave out start and end for today.",
            tier=Tier.SAFE,
            parameters=_object(
                {
                    "start": _string("ISO-8601 date or time to look from."),
                    "end": _string("ISO-8601 date (that whole day included) or time to look until."),
                    "query": _string("Optional words to match."),
                },
                [],
            ),
            async_run=_list_events,
        ),
        Tool(
            name="create_calendar_event",
            description=(
                "Add an event to the user's Google Calendar. Attendees get an email invite. "
                "Always asks the user for approval first."
            ),
            tier=Tier.ALWAYS_CONFIRM,
            parameters=_object(
                {
                    "title": _string("Event title."),
                    "start": _string("ISO-8601 start with UTC offset, e.g. 2026-09-22T16:00:00+05:30"),
                    "end": _string("ISO-8601 end with UTC offset."),
                    "attendees": {**addresses, "description": "Email addresses to invite."},
                    "location": _string("Optional place."),
                    "description": _string("Optional details."),
                },
                ["title", "start", "end"],
            ),
            async_run=_create_event,
        ),
        Tool(
            name="search_email",
            description=(
                "Search the user's Gmail. Returns ids, senders, subjects and short previews. "
                "Uses Gmail search, e.g. 'from:nisha newer_than:7d' or 'is:unread in:inbox'."
            ),
            tier=Tier.SAFE,
            parameters=_object(
                {
                    "query": _string("Gmail search query."),
                    "limit": {"type": "integer", "description": "How many, 1 to 25. Default 10."},
                },
                ["query"],
            ),
            async_run=_search_email,
        ),
        Tool(
            name="read_email",
            description="Read one email in full, using an id from search_email.",
            tier=Tier.SAFE,
            parameters=_object({"message_id": _string("Id from search_email.")}, ["message_id"]),
            async_run=_read_email,
        ),
        Tool(
            name="send_email",
            description=(
                "Send an email from the user's Gmail. Always asks the user for approval first. "
                "To reply, set reply_to_message_id and keep the subject as 'Re: <original subject>'."
            ),
            tier=Tier.ALWAYS_CONFIRM,
            parameters=_object(
                {
                    "to": {**addresses, "description": "Recipient email addresses."},
                    "subject": _string("Subject line."),
                    "body": _string("Plain-text message, exactly as it should be sent."),
                    "reply_to_message_id": _string("Id from search_email when replying."),
                },
                ["to", "subject", "body"],
            ),
            async_run=_send_email,
        ),
    ]
