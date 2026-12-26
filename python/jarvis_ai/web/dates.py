"""Dates written in web text, so a model's dates can be checked against what a page really says."""

import re
from datetime import date, timedelta

_MONTHS = {m: i for i, m in enumerate(("jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec"), 1)}
MONTH = (
    r"(jan(?:uary)?|feb(?:ruary)?|mar(?:ch)?|apr(?:il)?|may|june?|july?|aug(?:ust)?|sept?(?:ember)?|oct(?:ober)?"
    r"|nov(?:ember)?|dec(?:ember)?)\b\.?"
)
_ISO = re.compile(r"(?<!\d)(20\d\d)[-/](\d{1,2})[-/](\d{1,2})(?!\d)")
_DAY_FIRST = re.compile(rf"(?<!\d)(\d{{1,2}})(?:st|nd|rd|th)?[\s-]+(?:of\s+)?{MONTH}(?:,?[\s-]+(20\d\d))?", re.IGNORECASE)
_MONTH_FIRST = re.compile(rf"\b{MONTH}[\s-]+(\d{{1,2}})(?:st|nd|rd|th)?(?!\d)(?:,?[\s-]+(20\d\d))?", re.IGNORECASE)
_AGO = re.compile(r"(\d+)\s+(minute|min|hour|hr|day|week)s?\s+ago", re.IGNORECASE)
_PUBLISHED_META = re.compile(
    r"<meta[^>]*(?:article:published_time|datePublished|parsely-pub-date)[^>]*>", re.IGNORECASE
)
_PUBLISHED_JSON = re.compile(r'"datePublished"\s*:\s*"(20\d\d-\d\d-\d\d)')


def parse_day(text: str) -> date | None:
    try:
        return date.fromisoformat(str(text).strip()[:10])
    except ValueError:
        return None


_PERIOD = re.compile(r"\b(?:last|past|previous)\s+(?:(\d{1,3}|two|three|four|six)\s+)?(day|week|month)s?\b", re.IGNORECASE)
_WORDS = {"two": 2, "three": 3, "four": 4, "six": 6}


def period_start(request: str, today: date) -> date | None:
    """The first day of a time the request names, such as "the last 14 days". None when it names none, or several."""
    starts = set()
    for count, unit in _PERIOD.findall(request):
        many = _WORDS.get(count.lower()) or int(count or 1)
        starts.add(today - timedelta(days=many * {"day": 1, "week": 7, "month": 30}[unit.lower()]))
    return starts.pop() if len(starts) == 1 else None


def _make(year: int, month: int, day: int) -> date | None:
    try:
        return date(year, month, day)
    except ValueError:
        return None


def find_dates(text: str, today: date, year: int | None = None) -> set[date]:
    """Every day named in the text. One without a year is in `year`, or the most recent such day."""
    found: set[date | None] = {_make(int(y), int(m), int(d)) for y, m, d in _ISO.findall(text)}

    def add(d: str, m: str, y: str) -> None:
        day = _make(int(y) if y else year or today.year, _MONTHS[m.lower()[:3]], int(d))
        if day and not y and not year and day > today + timedelta(days=7):
            day = _make(day.year - 1, day.month, day.day)
        found.add(day)

    for d, m, y in _DAY_FIRST.findall(text):
        add(d, m, y)
    for m, d, y in _MONTH_FIRST.findall(text):
        add(d, m, y)
    for count, unit in _AGO.findall(text):
        days = {"d": 1, "w": 7}.get(unit[0].lower(), 0)
        if int(count) < 1000:
            found.add(today - timedelta(days=int(count) * days))
            if not days:  # some hours ago can be yesterday
                found.add(today - timedelta(days=1))
    if re.search(r"\byesterday\b", text, re.IGNORECASE):
        found.add(today - timedelta(days=1))
    return {day for day in found if day}


def published(html: str) -> str:
    """The day an article says it was published, or "". Lists of articles carry many days, so they have none."""
    for tag in _PUBLISHED_META.findall(html):
        if day := re.search(r'content\s*=\s*["\'](20\d\d-\d\d-\d\d)', tag, re.IGNORECASE):
            return day.group(1) if parse_day(day.group(1)) else ""
    days = set(_PUBLISHED_JSON.findall(html))
    return days.pop() if len(days) == 1 else ""
