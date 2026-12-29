from datetime import datetime, timedelta

from jarvis_ai.user_settings.tz import resolve_zone


def format_datetime_local(dt: datetime, timezone: str) -> str:
    """Human-readable local time for confirmations and prompts."""
    tz = resolve_zone(timezone)
    if dt.tzinfo is None:
        from datetime import timezone as tz_mod

        dt = dt.replace(tzinfo=tz_mod.utc)
    local = dt.astimezone(tz)
    clock = local.strftime("%I:%M %p").lstrip("0")
    tz_label = local.tzname() or timezone
    return f"{local.strftime('%a %d %b %Y')}, {clock} {tz_label}"


def now_local_iso(timezone: str) -> str:
    tz = resolve_zone(timezone)
    return datetime.now(tz).strftime("%A %Y-%m-%d %H:%M %Z")


def coming_days(timezone: str) -> str:
    """Small models can't work out which date a Friday is, so the week ahead is written out."""
    today = datetime.now(resolve_zone(timezone))
    days = [f"{today + timedelta(days=n):%A %Y-%m-%d}" for n in range(1, 8)]
    return f"tomorrow is {', then '.join(days)}"
