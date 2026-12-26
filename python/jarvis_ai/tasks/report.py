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

from jarvis_ai.web.dates import MONTH, find_dates, parse_day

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
_POINT_NAME = re.compile(r"^[*_]{0,3}[\w ]{2,40}:[*_]{0,3}\s*")
_CHILD = re.compile(r"\s+\S")
_BOLD_TITLE = re.compile(r"\s*\*\*[^*]+\*\*:?\s*$")
_NUMBERED = re.compile(r"^(\d+)([.)]\s)")
_URL = re.compile(r"\]\((https?://[^)\s]+)\)")
_HEADING = re.compile(r"\s*(#{1,6})\s")
_ADVICE = re.compile(
    r"\b(?:should|do first|build first|advice|recommend\w*|suggest\w*|tips?|ideas?|features?|risks?|next steps?|strateg\w+|actions?|what to)\b", re.IGNORECASE
)
_SOURCES = re.compile(r"\s*(?:#{1,6}\s*)?\**sources?\**\s*:?\**\s*$", re.IGNORECASE)
_OPENING_DAY = re.compile(rf"^on (?:{MONTH}\s+\d{{1,2}}|\d{{1,2}}\s+{MONTH})(?:,?\s+20\d\d)?,?\s+(?=\S)", re.IGNORECASE)

_ENDING = re.compile(r"(?<=\w{3})(?:ing|ed|e|y|i)$")
_COMMON = frozenset(
    "about across after also and are been but can for from had has have into its more new not now over said says that the their "
    "them they this to up was were which while will with within would".split()
)
_MEANING = re.compile(r"[,;:.]?\s+(?:meaning|(?:this|which|that) means|signal\w+|showing|highlighting)\b|\.\s+(?=[A-Z])", re.IGNORECASE)
_LAST = re.compile(
    r"\b(?:should|do first|to do|advice|recommend\w*|suggest\w*|tips?|ideas?|next steps?|strateg\w+|actions?|takeaways?)\b", re.IGNORECASE
)
_LIMIT = re.compile(r"\b(?:in|at|across|for|among) (?:some|several|select|selected|certain|a few|parts of) [^\W\d_]+", re.IGNORECASE)
_LIMITED = re.compile(r"\b(?:some|several|select|selected|certain|few|parts)\b", re.IGNORECASE)
_SIZES = {"cr": "crore", "crores": "crore", "lakhs": "lakh", "mn": "million", "bn": "billion"}
_SIZED = re.compile(r"(?<![\w.])(\d[\d,]*(?:\.\d+)?)\s?(crores?|cr|lakhs?|million|mn|billion|bn)\b", re.IGNORECASE)
_COUNT_WORDS = {"ten": "10", "eleven": "11", "twelve": "12", "fifteen": "15", "twenty": "20", "thirty": "30", "fifty": "50", "hundred": "100"}
ABSENT = re.compile(
    r"\b(?:could(?:n[’']t| not)(?: be)? (?:find|found|located?)|(?:was|were|is|are)(?:n[’']t| not) found|not found"
    r"|no (?:information|records?|mention|results?)\b)",
    re.IGNORECASE,
)


def stems(text: str) -> set[str]:
    """The words that say what a text is about, without dates, numbers and endings."""
    plain = _DATE_WORDS.sub(" ", _LINK.sub(r"\1", text)).lower()
    words = (w for w in _WORD.findall(plain) if not w[0].isdigit() and w not in _COMMON)
    return {_ENDING.sub("", w[:-1] if w[-1] == "s" and w[-2] != "s" and len(w) > 3 else w) for w in words}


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


def page_numbers(text: str) -> list[str]:
    """Every number on a page, also the ones in words that a report would write as a number."""
    said = [n for word, n in _COUNT_WORDS.items() if re.search(rf"\b{word}\b", text, re.IGNORECASE)]
    return list(dict.fromkeys([*map(_plain, _numbers_all(text)), *said, *(_sized(m) for m in _SIZED.finditer(text))]))


def _sized(found: re.Match) -> str:
    return f"{_plain(found[1].replace(',', ''))} {_SIZES.get(found[2].lower(), found[2].lower())}"


def _figures(text: str) -> dict[str, str]:
    """Each number as written -> as page_numbers has it. "100 crore" is another figure than the 100 in "100 cities"."""
    sized = {m[1].replace(",", ""): _sized(m) for m in _SIZED.finditer(text)}
    return {n: sized.get(n, _plain(n)) for n in _numbers(text)}


def _plain(number: str) -> str:
    return number.rstrip("0").rstrip(".") if "." in number else number


def lost_limit(text: str, note: str) -> str:
    """Words like "in some locations" that the note has and a report of the same story left out, or ""."""
    found = _LIMIT.search(note)
    numbers = set(_numbers(text))
    if not found or _LIMITED.search(text) or numbers and not numbers & set(_numbers(note)) or not same_story(text, note):
        return ""
    return found[0]


def elsewhere(item: Item, cited: list[str], others: list[tuple[str, str, list[str]]]) -> list[tuple[str, str]]:
    """(figure, page) for numbers that aren't on the cited page but on another one that was read.

    others = (a line of the notes, its page, that page's numbers). The line must be about the same thing: some page has any number."""
    found = []
    for number, figure in _figures(item.text).items():
        if figure in cited:
            continue
        page = next((url for line, url, there in others if figure in there and figure in _figures(line).values()
                     and len(stems(line) & stems(item.text)) >= 3), "")
        if page:
            digits = r",?".join(number)
            whole = re.search(rf"(?:[₹$€]|Rs\.?|INR)?\s?(?<![\w.]){digits}(?![\d.]\d)(?:%|\s(?:crore|lakh|million|billion|percent|per cent)\b)?", item.text)
            found.append((whole[0].strip() if whole else number, page))
    return found


def split_advice(answer: str) -> tuple[str, str]:
    """(the rest, the parts that say what to do). Those rest on the news, so they come after it."""
    lines = answer.splitlines()
    rest, last, i = [], [], 0
    while i < len(lines):
        level = _level(lines[i])
        end = i + 1
        if level and _LAST.search(lines[i]):
            while end < len(lines) and not 0 < _level(lines[end]) <= level:
                end += 1
            # The title of the whole answer is no part of it.
            title = not any(x.strip() for x in rest) and end == len(lines) and any(_level(x) for x in lines[i + 1 : end])
            if not title:
                last += [*lines[i:end], ""]
                i = end
                continue
            end = i + 1
        rest += lines[i:end]
        i = end
    return "\n".join(rest).strip(), "\n".join(last).strip()


def _without_absent(answer: str, name: str) -> str:
    """The model's own sentences saying the name wasn't found. The report says it once, in the same words every time."""
    words = set(re.findall(r"\w+", name.lower()))
    out = []
    for line in answer.splitlines():
        parts = re.split(r"(?<=[.!?])\s+", line)
        kept = [p for p in parts if not (ABSENT.search(p) and words <= set(re.findall(r"\w+", p.lower())))]
        if len(kept) == len(parts):
            out.append(line)
        elif kept:
            out.append(" ".join(kept))
    return "\n".join(out)


def admit_unseen(answer: str, names: list[str]) -> str:
    """For names that no page or search result had: whatever the answer says about them is about something else."""
    for name in names:
        answer = _without_absent(answer, name)
        lines, out, inside, admitted = answer.splitlines(), [], 0, False
        words = set(re.findall(r"\w+", name.lower()))
        sorry = f"I couldn’t find “{name}” on any page I read, so I can’t say anything about it."
        for line in lines:
            level = _level(line)
            if inside and level and level <= inside:
                inside = 0
            if inside:
                continue
            out.append(line)
            if level and words <= set(re.findall(r"\w+", line.lower())):
                inside, admitted = level, True
                out += [sorry, ""]
        answer = "\n".join(out).strip()
        if not admitted:
            answer = f"{sorry}\n\n{answer}".strip()
    return answer


def split_absent(answer: str, rows: list[dict[str, Any]]) -> tuple[str, list[dict[str, Any]]]:
    """Something that wasn't found is no finding: it belongs in the answer."""
    absent = [r for r in rows if parse_day(r["date"]) is None and ABSENT.search(r["text"])]
    if absent and not ABSENT.search(answer):
        answer = "\n\n".join([answer, *(r["text"] for r in absent)]).strip()
    return answer, [r for r in rows if r not in absent]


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
    since: date | None = None,
    page_days: dict[str, list[str]] | None = None,
    lists: dict[str, dict[str, Any]] | None = None,
    remembered: set[str] = frozenset(),
) -> list[Item]:
    """page_days = the days each opened page names. lists = opened pages that list many stories, each with its own day."""
    items = []
    for row in rows:
        url, doubts = row["url"], []
        key = same(url)
        page_day = parse_day(published.get(key, ""))
        timeless = row["date"].lower() == "none"
        day = parse_day(row["date"])
        if page_day is None and key in (lists or {}):
            near = {d for d in beside(row["text"], lists[key]["text"], today) if d <= today}
            if day not in near:
                # Before or after the start: that much is sure only when all of them agree.
                sure = len({since is None or d >= since for d in near}) == 1
                day = max(near) if near and (len(near) == 1 or since and sure) else None
        elif day and page_day is None and day.isoformat() not in ((page_days or {}).get(key) or days):
            day = None  # no page or search result named this day
        if day and day > today:
            day = None
        # A page's own day says when news came out. For a price it would only look like news.
        if page_day and (day > page_day if day else since or not timeless):
            day = page_day
        if not url:
            if not linkless_ok:
                doubts.append("no link")
        elif key not in seen:
            url = ""
            doubts.append("its link couldn’t be matched")
        elif key not in opened:
            doubts.append("from an earlier report, not opened this time" if key in remembered else "only seen in a search preview")
        if strange := strange_numbers(row["text"], sources):
            doubts.append(f"I couldn’t find {', '.join(strange[:3])} in what I read")
        items.append(Item(row["text"], url, day, timeless, doubts, row.get("more", [])))
    return items


def beside(text: str, page: str, today: date) -> set[date]:
    """The days printed next to this story on a page that lists many. They stand under or over it, so there can be two."""
    about, lines = stems(_MEANING.split(text)[0]), page.splitlines()
    days = [find_dates(line, today) if len(line) <= 80 else find_dates(line[:30], today) for line in lines]
    scores = [len(about & stems(line)) for line in lines]
    best = max(scores, default=0)
    if best < 3 or best < 0.3 * len(about):
        return set()
    near: set[date] = set()
    for i, score in enumerate(scores):
        if score < best:
            continue
        if days[i]:
            near |= days[i]
            continue
        near |= next((d for d in days[i + 1 : i + 5] if d), set())
        near |= next((d for d in reversed(days[:i]) if d), set())
    return near


def article_link(text: str, page_links: list[list[str]]) -> str:
    """The link on a list page whose headline tells this story, or ""."""
    about = stems(_MEANING.split(text)[0])
    best, best_share = "", 0.0
    for label, url in page_links:
        words = stems(label)
        shared = len(words & about)
        if shared >= 3 and (share := shared / len(words)) >= 0.35 and share > best_share:
            best, best_share = url, share
    return best


def same_story(a: str, b: str) -> bool:
    one, two = stems(_MEANING.split(a)[0]), stems(_MEANING.split(b)[0])
    shared = len(one & two)
    return shared >= 4 and shared >= 0.55 * min(len(one), len(two))


def merge(items: list[Item]) -> list[Item]:
    """One entry per story. What another page adds is kept under it."""
    kept: list[Item] = []
    for item in sorted(items, key=lambda i: bool(i.doubts)):
        first = next(
            (k for k in kept if same_story(k.text, item.text) and (not k.day or not item.day or abs((k.day - item.day).days) <= 3)), None
        )
        if first is None:
            kept.append(item)
        elif not item.doubts:
            first.more.append(f"Also reported: {_MEANING.split(item.text)[0].rstrip('.')}.{_site_link(item)}")
    return kept


def without_repeats(answer: str, rows: list[dict[str, Any]]) -> tuple[str, list[dict[str, Any]]]:
    """The answer without its own copy of the findings and sources, which are listed below it with their labels.

    Points written under a removed line move to its finding, so nothing is left without its subject."""
    if not rows:
        return answer, rows
    rows = [{**row, "more": []} for row in rows]
    found = [stems(row["text"]) for row in rows]
    all_lines = answer.splitlines()
    kept: list[str] = []
    advice = False  # advice shares words with the news behind it, and must stay
    number, under = 0, None  # under = the finding whose line was just removed
    for i, line in enumerate(all_lines):
        if _SOURCES.match(line):
            break
        if _CHILD.match(line):
            if under is None:
                kept.append(line)
            elif (point := _BULLET.sub("", line, count=1).strip()) and not _SOURCE_POINT.match(point) and len(under["more"]) < 4:
                if not same_story(_POINT_NAME.sub("", point), under["text"]):
                    under["more"].append(point[:400])
            continue
        if set(line.strip()) == {"-"}:  # a rule across the page
            continue
        if not line.strip():
            kept.append(line)
            continue
        if _level(line):
            advice = bool(_ADVICE.search(line))
        under = _same_story(line, _block(all_lines, i), rows, found) if _BULLET.match(line) and not advice else None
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


def _block(lines: list[str], start: int) -> str:
    """A list line with the points under it."""
    end = start + 1
    while end < len(lines) and (not lines[end].strip() or _CHILD.match(lines[end])):
        end += 1
    return "\n".join(lines[start:end])


def _same_story(line: str, block: str, rows: list[dict[str, Any]], found: list[set[str]]) -> dict[str, Any] | None:
    """The finding this list line repeats, by its words, its first point, or the page they link to."""
    first_point = next((_POINT_NAME.sub("", _BULLET.sub("", x, count=1)) for x in block.splitlines()[1:] if x.strip()), "")
    if told := next((row for row in rows if first_point and same_story(first_point, row["text"])), None):
        return told
    words = stems(line)
    best, best_share = None, 0.0
    for row, there in zip(rows, found):
        shared = len(words & there)
        share = shared / len(words) if shared > 1 else 0
        # The same page as well makes it the same story sooner.
        if share >= (0.3 if row["url"] and row["url"] in block else 0.5) and share > best_share:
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


def _site_link(item: Item) -> str:
    site = urlsplit(item.url).netloc.removeprefix("www.")
    return f" [{site}]({item.url})" if item.url and item.url not in item.text else ""


def _line(item: Item, since: date | None) -> str:
    when = f"**{item.day.day} {item.day:%b %Y}**: " if item.day else "" if item.timeless or since is None else "**Date unknown**: "
    text = _OPENING_DAY.sub("", item.text) if item.day else item.text
    if text != item.text:
        text = text[:1].upper() + text[1:]
    link = _site_link(item)
    doubt = f" ({'; '.join(item.doubts)})" if item.doubts else ""
    return "\n".join([f"- {when}{text}{link}{doubt}", *(f"  - {point}" for point in item.more)])


def render(answer: str, items: list[Item], since: date | None, last: str = "") -> str:
    """since = the first day that counts as new. Newest first within each part. last = what comes after the lists."""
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
            parts.append(f"### {title}\n" + "\n".join(_line(row, since) for row in rows))
    return "\n\n".join([*parts, *([last] if last else [])])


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
