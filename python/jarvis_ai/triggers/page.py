"""Start a routine when a web page or a price on it changes."""

import re
from datetime import datetime, timedelta
from hashlib import blake2b
from typing import Any
from urllib.parse import urlsplit, urlunsplit

from jarvis_ai.tools.outside import outside_text
from jarvis_ai.triggers.base import Event, Found, NotConnected, TriggerError
from jarvis_ai.web.page import Page
from jarvis_ai.web.price import Price, money
from jarvis_ai.web.search import WebError

WATCH = ("new", "price", "drop")  # new words on it, any other price, a lower price
MAX_URL, MAX_PHRASES, MAX_PHRASE = 2000, 10, 80
MAX_SEEN = 5000  # lines remembered, so something shown in turns is new only once
SHOWN_NEW, SHOWN_OLD, SHOWN_PAGE = 4000, 1500, 4000  # characters the bot is shown
_TIMES = re.compile(
    r"\b(?:just now|today|yesterday|tomorrow|(?:an?|one|a few) (?:second|minute|hour|day|week|month|year)s? ago|(?:mon|tues|wednes|thurs|fri|satur|sun)day"
    r"|(?:jan|feb|mar|apr|may|jun|jul|aug|sept?|oct|nov|dec)[a-z]*)\b"
)
_UNITS = re.compile(r"#\s?(?:s|m|h|d|w|secs?|mins?|hrs?|seconds?|minutes?|hours?|days?|weeks?|months?|years?)\b(?: ago\b)?")


def _url(raw: Any) -> str:
    url = str(raw or "").strip()
    if not url:
        raise TriggerError("Give the web address of the page to watch.")
    if "://" not in url:
        url = f"https://{url}"
    try:
        parts = urlsplit(url)
        ok = parts.scheme.lower() in ("http", "https") and "." in (parts.hostname or "").strip(".") and not parts.username and parts.port in (None, 80, 443)
    except ValueError:
        ok = False
    if not ok or len(url) > MAX_URL or re.search(r"\s", url):
        raise TriggerError("That isn’t a web address I can open. Copy the whole address from your browser.")
    return urlunsplit((parts.scheme.lower(), parts.netloc.lower(), parts.path or "/", parts.query, ""))


def tidy(raw: dict[str, Any]) -> dict[str, Any]:
    """Raises TriggerError."""
    watch = raw.get("watch") or "new"
    if watch not in WATCH:
        raise TriggerError("A page can be watched for something new, another price or a lower price.")
    words = [" ".join(str(w).split())[:MAX_PHRASE] for w in raw.get("words") or []] if watch == "new" else []
    words = list(dict.fromkeys(filter(None, words)))
    if len(words) > MAX_PHRASES:
        raise TriggerError(f"Use at most {MAX_PHRASES} phrases.")
    below = raw.get("below") if watch == "drop" else None
    if below is not None:
        below = round(float(below), 2)
        if not 0 < below < 1e12:
            raise TriggerError("The price must be more than 0.")
        below = int(below) if below.is_integer() else below
    return {"kind": "page", "url": _url(raw.get("url")), "watch": watch, "words": words, "below": below}


def unfinished(trigger: dict[str, Any]) -> bool:
    return not trigger["url"]


def _short(url: str) -> str:
    parts = urlsplit(url)
    text = parts.netloc.removeprefix("www.") + parts.path.rstrip("/")
    return text if len(text) <= 60 else text[:59] + "…"


def describe(trigger: dict[str, Any]) -> str:
    """Such as: when the price on shop.example/chair drops to 5,000 or less"""
    where = _short(trigger["url"]) if trigger["url"] else "a web page"
    if trigger["watch"] == "price":
        return f"when the price on {where} changes"
    if trigger["watch"] == "drop":
        return f"when the price on {where} drops" + (f" to {money(trigger['below'])} or less" if trigger["below"] else "")
    words = " or ".join(f"“{w}”" for w in trigger["words"])
    return f"when something new{f' with {words}' if words else ''} appears on {where}"


def _lines(page: Page) -> list[str]:
    return list(dict.fromkeys(line for line in (" ".join(raw.split()) for raw in page.text.splitlines()) if line))


def _mark(line: str) -> str:
    """The same for lines that differ only in a number or a time, such as "3 min ago" and "1,204 views". "" = says nothing."""
    text = re.sub(r"\d+(?:[.,:]\d+)*", "#", line.lower())
    text = _UNITS.sub("#", _TIMES.sub("#", text))
    text = re.sub(r"(\w{3})s\b", r"\1", text)  # 1 point, 2 points
    letters = re.sub(r"[^\w]|[\d_]", "", text)
    return blake2b(re.sub(r"[#\W]+", " ", text).strip().encode(), digest_size=6).hexdigest() if len(letters) > 2 else ""


def _having(lines: list[str], words: list[str]) -> list[str]:
    return [line for line in lines if any(w.lower() in line.lower() for w in words)]


def _cut(lines: list[str], limit: int) -> str:
    text = "\n".join(lines)
    return text if len(text) <= limit else text[:limit].rstrip() + "\n(The rest is cut off.)"


def _event(trigger: dict[str, Any], page: Page, title: str, first: str, said: str, new: list[str] | None = None) -> Event:
    """first = from Jarvis. said = from the page. new = the lines that weren't there before."""
    if new:  # last, and without them in the rest: models report old things as new when they see the page as a whole
        old = [line for line in _lines(page) if line not in set(new)]
        rest = f"Already there before, so not new:\n{_cut(old, SHOWN_OLD)}\n\n{said}"
    else:
        rest = f"{said}\n\nThe page now:\n{_cut(_lines(page), SHOWN_PAGE)}"
    return Event(
        title=title,
        text=f"{first} Its address: {trigger['url']}\n"
        + outside_text(f"Page: {page.title or _short(trigger['url'])}\n{rest}"),
    )


class PageSource:
    noun = "page change"
    tool = "read_page"
    denied = "isn’t allowed to read web pages. Change that on its page in Bots."
    every = timedelta(minutes=15)
    single = True
    most = 10

    def __init__(self, web) -> None:
        self._web = web

    async def ready(self, user_id: str) -> None:
        if self._web is None:
            raise NotConnected("Reading web pages isn’t set up on this server yet.")

    async def start(self, user_id: str, trigger: dict[str, Any]) -> dict[str, Any]:
        page = await self._open(user_id, trigger)
        if trigger["watch"] == "new":
            return self._new(trigger, page, {})[1]
        price = self._price(page)
        state = self._priced(price)
        if trigger["below"] and price.amount <= trigger["below"]:
            state["amount"] = None  # low enough already, so the first look starts it
        return state

    async def look(self, user_id: str, trigger: dict[str, Any], since: datetime, known, state: dict[str, Any] | None) -> Found:
        if state is None:
            return Found(state=await self.start(user_id, trigger))
        page = await self._open(user_id, trigger)
        if trigger["watch"] == "new":
            lines, after = self._new(trigger, page, state)
            if not lines:
                return Found(state=after)
            event = _event(trigger, page, page.title[:80] or _short(trigger["url"]), "Something new is on a page the user watches. Only what is under “New on it” is new.",
                           f"New on it:\n{_cut(lines, SHOWN_NEW)}", lines)
        else:
            price, before = self._price(page, state), state["amount"]
            after = self._priced(price)
            wanted = (before is None or price.amount < before) and (not trigger["below"] or price.amount <= trigger["below"])
            if price.amount == before or (trigger["watch"] == "drop" and not wanted):
                return Found(state=after)
            was = f" It was {money(before, price.currency)} before." if before is not None else ""
            event = _event(trigger, page, f"Price {price}", "The price changed on a page the user watches.", f"The price now: {price}.{was}")
        # The same look done twice, after a crash, has the same key.
        key = blake2b(repr((state, after)).encode(), digest_size=12).hexdigest() + f":{since.timestamp():.0f}"
        return Found(match=[key], events={key: event}, state=after)

    async def read(self, user_id: str, key: str) -> Event:
        raise TriggerError("That change isn’t kept any more.")

    async def latest(self, user_id: str, trigger: dict[str, Any], skill_id: str) -> Event:
        """How the page is now."""
        page = await self._open(user_id, trigger)
        if trigger["watch"] == "new":
            lines = _having(_lines(page), trigger["words"])
            said = f"With the words the user watches for:\n{_cut(lines, SHOWN_NEW)}" if lines else ""
            title = page.title[:80] or _short(trigger["url"])
        else:
            price = self._price(page)
            title, said = f"Price {price}", f"The price now: {price}."
        return _event(trigger, page, title, "The user is trying this out, so nothing changed yet. Work with the page as it is now.", said)

    async def _open(self, user_id: str, trigger: dict[str, Any]) -> Page:
        await self.ready(user_id)
        try:
            return await self._web.look_at(trigger["url"])
        except WebError as exc:
            raise TriggerError(str(exc)) from exc

    @staticmethod
    def _price(page: Page, state: dict[str, Any] | None = None) -> Price:
        price = page.price
        if price is None:
            raise TriggerError("I can’t find one clear price on that page. Watch it for something new instead.")
        if state is not None and (price.currency, price.exact) != (state["currency"], state["exact"]):
            raise TriggerError("I can’t find the same price on that page any more. If the page changed for good, turn this routine off and on again.")  # another number, not a change
        return price

    @staticmethod
    def _priced(price: Price) -> dict[str, Any]:
        return {"amount": price.amount, "currency": price.currency, "exact": price.exact, "now": str(price)}

    @staticmethod
    def _new(trigger: dict[str, Any], page: Page, state: dict[str, Any]) -> tuple[list[str], dict[str, Any]]:
        """(the new lines, the state after)"""
        lines = _lines(page)
        if trigger["words"]:  # then every change counts, also one that was there before, such as "in stock"
            found = [line[:500] for line in _having(lines, trigger["words"])][:200]
            before = set(state.get("lines", ()))
            return [line for line in found if line not in before], {"lines": found}
        marks = {mark: line for line in reversed(lines) if (mark := _mark(line))}
        seen = state.get("seen", [])
        known = set(seen)
        new = [line for mark, line in reversed(marks.items()) if mark not in known]
        return new, {"seen": [*(m for m in seen if m not in marks), *marks][-MAX_SEEN:]}
