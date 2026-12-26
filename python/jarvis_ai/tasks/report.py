"""Turn what the bot hands over into the report the user reads.

The model writes; this decides what counts as new, old or unconfirmed, from what was really opened and read.
"""

from __future__ import annotations

import re
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import date
from typing import Any
from urllib.parse import urlsplit

from jarvis_ai.web.dates import MONTH, parse_day

MAX_FINDINGS = 20
_NUMBER = re.compile(r"(?<![\w.])\d[\d,]*(?:\.\d+)?")
_DATE_WORDS = re.compile(
    rf"\b(?:\d{{1,2}}(?:st|nd|rd|th)?\s+)?{MONTH}\s*(?:\d{{1,2}}(?:st|nd|rd|th)?\b)?,?"
    r"|\b(?:19|20)\d\d(?:-\d\d-\d\d)?\b",
    re.IGNORECASE,
)

_WORD = re.compile(r"[^\W_]{3,}|\d[\d,.]*\d")
_LINK = re.compile(r"\[([^\]]*)\]\([^)]*\)")
_BULLET = re.compile(r"\s*(?:[-*•]|\d+[.)])\s+")
_SOURCE_POINT = re.compile(r"[*_]*(?:sources?|links?|date)\b[*_]*:", re.IGNORECASE)
_CHILD = re.compile(r"\s+\S")
_BOLD_TITLE = re.compile(r"\s*\*\*[^*]+\*\*:?\s*$")
_NUMBERED = re.compile(r"^(\d+)([.)]\s)")
_URL = re.compile(r"\]\((https?://[^)\s]+)\)")
_HEADING = re.compile(r"\s*(#{1,6})\s")
_SOURCES = re.compile(r"\s*(?:#{1,6}\s*)?\**sources?\**\s*:?\**\s*$", re.IGNORECASE)
_OPENING_DAY = re.compile(rf"^on (?:{MONTH}\s+\d{{1,2}}|\d{{1,2}}\s+{MONTH})(?:,?\s+20\d\d)?,?\s+(?=\S)", re.IGNORECASE)


@dataclass
class Item:
    text: str
    url: str
    day: date | None  # when it happened, or when the page about it was published
    timeless: bool  # a price or a feature: no day to give
    doubts: list[str]
    more: list[str] = field(default_factory=list)  # the points the answer made about it


def read_findings(raw: Any) -> list[dict[str, Any]]:
    rows = []
    for item in raw if isinstance(raw, list) else []:
        if isinstance(item, dict) and (text := " ".join(str(item.get("text") or "").split())[:600]):
            rows.append({"text": text, "date": str(item.get("date") or "unknown").strip(), "url": str(item.get("url") or "").strip()})
    return rows[:MAX_FINDINGS]


def _numbers(text: str) -> list[str]:
    plain = _DATE_WORDS.sub(" ", re.sub(r"https?://\S+", " ", text))
    return list(dict.fromkeys(n.replace(",", "") for n in _NUMBER.findall(plain) if len(n.replace(",", "")) > 1))


def strange_numbers(text: str, sources: str) -> list[str]:
    """Numbers that were never in the sources."""
    seen = set(n.rstrip("0").rstrip(".") if "." in n else n for n in _numbers_all(sources))
    return [n for n in _numbers(text) if (n.rstrip("0").rstrip(".") if "." in n else n) not in seen]


def _numbers_all(text: str) -> list[str]:
    return [n.replace(",", "") for n in _NUMBER.findall(text)]


def judge(
    rows: list[dict[str, str]],
    *,
    opened: set[str],
    seen: set[str],
    published: dict[str, str],
    days: set[str],
    sources: str,
    today: date,
    linkless_ok: bool,
    same,
) -> list[Item]:
    items = []
    for row in rows:
        url, doubts = row["url"], []
        key = same(url)
        page_day = parse_day(published.get(key, ""))
        timeless = row["date"].lower() == "none"
        day = parse_day(row["date"])
        if day and page_day is None and day.isoformat() not in days:
            day = None  # no page or search result named this day
        if day and day > today:
            day = None
        if page_day and (day is None or day > page_day):
            day = page_day
        if not url:
            if not linkless_ok:
                doubts.append("no link")
        elif key not in seen:
            url = ""
            doubts.append("its link couldn’t be matched")
        elif key not in opened:
            doubts.append("only seen in a search preview")
        if strange := strange_numbers(row["text"], sources):
            doubts.append(f"I couldn’t find {', '.join(strange[:3])} in what I read")
        items.append(Item(row["text"], url, day, timeless, doubts, row.get("more", [])))
    return items


def without_repeats(answer: str, rows: list[dict[str, Any]]) -> tuple[str, list[dict[str, Any]]]:
    """The answer without its own copy of the findings and sources, which are listed below it with their labels.

    Points written under a removed line move to its finding, so nothing is left without its subject."""
    if not rows:
        return answer, rows
    rows = [{**row, "more": []} for row in rows]
    found = [set(_WORD.findall(row["text"].lower())) for row in rows]
    kept: list[str] = []
    number, under = 0, None  # under = the finding whose line was just removed
    for line in answer.splitlines():
        if _SOURCES.match(line):
            break
        if _CHILD.match(line):
            if under is None:
                kept.append(line)
            elif (point := _BULLET.sub("", line, count=1).strip()) and not _SOURCE_POINT.match(point) and len(under["more"]) < 4:
                under["more"].append(point[:400])
            continue
        if set(line.strip()) == {"-"}:  # a rule across the page
            continue
        if not line.strip():
            kept.append(line)
            continue
        under = _same_story(line, rows, found) if _BULLET.match(line) else None
        if under is not None:
            continue
        if _NUMBERED.match(line):
            number += 1
            line = _NUMBERED.sub(rf"{number}\2", line)
        else:
            number = 0
        kept.append(line)
    # A heading with nothing left under it goes too.
    lines: list[str] = []
    for line in reversed(kept):
        below = next((x for x in reversed(lines) if x.strip()), "")
        level = _level(line)
        if level and (not below or 0 < _level(below) <= level):
            continue
        lines.append(line)
    return re.sub(r"\n{3,}", "\n\n", "\n".join(reversed(lines))).strip(), rows


def tells(text: str, page: str) -> bool:
    """Whether the page has the story: most of the words its first sentence starts with, and every number there."""
    start = " ".join(text.split()[:18])
    words = {w for w in _WORD.findall(start.lower()) if len(w) > 3}
    there = set(_WORD.findall(page.lower()))
    return len(words) >= 4 and len(words & there) >= 0.7 * len(words) and not strange_numbers(start, page)


def _same_story(line: str, rows: list[dict[str, Any]], found: list[set[str]]) -> dict[str, Any] | None:
    words = set(_WORD.findall(_LINK.sub(r"\1", line).lower()))
    best, best_share = None, 0.0
    for row, there in zip(rows, found):
        share = len(words & there) / len(words) if words else 0
        # The same page as well makes it the same story sooner.
        if share >= (0.3 if row["url"] and row["url"] in line else 0.5) and share > best_share:
            best, best_share = row, share
    return best


def _level(line: str) -> int:
    """1 to 6 for a heading, 7 for a line that is only a bold title, else 0."""
    heading = _HEADING.match(line)
    return len(heading[1]) if heading else 7 if _BOLD_TITLE.match(line) else 0


def with_days(answer: str, since: date | None, published: Callable[[str], str]) -> str:
    """When the task is about news, say how old the page behind each linked line is."""
    if since is None:
        return answer
    lines = []
    for line in answer.splitlines():
        if urls := _URL.findall(line):
            days = [day for url in urls if (day := parse_day(published(url)))]
            when = f"{max(days).day} {max(days):%b %Y}" if days else "date unknown"
            line = f"{line.rstrip()} ({when})"
        lines.append(line)
    return "\n".join(lines)


def _line(item: Item) -> str:
    when = f"**{item.day.day} {item.day:%b %Y}**: " if item.day else "" if item.timeless else "**Date unknown**: "
    text = _OPENING_DAY.sub("", item.text) if item.day else item.text
    if text != item.text:
        text = text[:1].upper() + text[1:]
    site = urlsplit(item.url).netloc.removeprefix("www.")
    link = f" [{site}]({item.url})" if item.url and item.url not in item.text else ""
    doubt = f" ({'; '.join(item.doubts)})" if item.doubts else ""
    return "\n".join([f"- {when}{text}{link}{doubt}", *(f"  - {point}" for point in item.more)])


def render(answer: str, items: list[Item], since: date | None) -> str:
    """since = the first day that counts as new. Newest first within each part."""
    items = sorted(items, key=lambda i: i.day or date.min, reverse=True)
    good = confirmed(items, since)
    older = [i for i in items if not i.doubts and since and i.day and i.day < since]
    rest = [i for i in items if i not in good and i not in older]
    parts = [answer.strip()] if answer.strip() else []
    if since and items and not good:
        parts.append(f"### What’s new\nNothing I could confirm since {_day(since)}.")
    for title, rows in (
        ("What’s new" if since else "What I found", good),
        ("Older, for background", older),
        ("Not confirmed", sorted(rest, key=lambda i: bool(i.doubts))),
    ):
        if rows:
            parts.append(f"### {title}\n" + "\n".join(map(_line, rows)))
    return "\n\n".join(parts)


def confirmed(items: list[Item], since: date | None) -> list[Item]:
    """Read on its own page, and new enough. Without a day, nobody can say it is new."""
    return [i for i in items if not i.doubts and (since is None or i.timeless and not i.day or i.day and i.day >= since)]


def _day(day: date) -> str:
    return f"{day.day} {day:%b %Y}"


def shortfall(items: list[Item], since: date | None, at_least: int) -> str:
    """One line when there are fewer findings than the user asked for, else ""."""
    count = len(confirmed(items, since))
    if count >= at_least:
        return ""
    return f"You asked for at least {at_least}. I could confirm {count or 'none'}{f' from {_day(since)} or later' if since else ''}."
