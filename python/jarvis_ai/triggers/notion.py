"""Start a routine when something new is in a Notion database, or when a Notion page changes."""

import json
import re
from datetime import datetime, timedelta, timezone
from hashlib import blake2b
from itertools import takewhile
from typing import Any
from urllib.parse import parse_qs, unquote, urlsplit
from uuid import UUID

from jarvis_ai.apps.catalog import NOTION
from jarvis_ai.tools.outside import outside_text
from jarvis_ai.triggers.app import AppSource, cut, moment, own
from jarvis_ai.triggers.base import Event, Found, TriggerError

WATCH = ("new", "change")
MAX_URL = 500
MAX_LINES = 5000
PAGE, PAGES = 100, 10  # of rows
SETTLED = timedelta(seconds=90)  # without an edit, so a routine doesn't start on half a sentence
SHOWN_NEW, SHOWN_OLD = 5000, 3000  # characters the bot is shown
_ID = re.compile(r"(?<![0-9a-f])(?:[0-9a-f]{32}|[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12})(?![0-9a-f])")
_HOSTS = ("notion.so", "notion.com", "notion.site")


def _id(text: str) -> str:
    """The last id in it, without dashes, or ""."""
    found = _ID.findall(text.lower())
    return found[-1].replace("-", "") if found else ""


def _url(raw: Any, watch: str) -> str:
    url = str(raw or "").strip()
    if not url:
        raise TriggerError("Give the link of the page or database in Notion.")
    if "://" not in url:
        url = f"https://{url}"
    try:
        parts = urlsplit(url)
        host = (parts.hostname or "").lower()
        ok = parts.scheme.lower() in ("http", "https") and any(host == h or host.endswith(f".{h}") for h in _HOSTS) and not parts.username
    except ValueError:
        ok = False
    if not ok or len(url) > MAX_URL or re.search(r"\s", url) or not _id(parts.path):
        raise TriggerError("That isn’t a link to a page or database in Notion. In Notion, open it, press Share and then Copy link.")
    query = parse_qs(parts.query)
    if watch == "change" and (page := _id(query.get("p", [""])[0])):  # a page opened on top of its database
        return f"https://{host}/{page}"
    view = _id(query.get("v", [""])[0]) if watch == "new" else ""
    return f"https://{host}{parts.path}" + (f"?v={view}" if view else "")


def is_link(url: str) -> bool:
    try:
        return bool(_url(url, "new"))
    except TriggerError:
        return False


def tidy(raw: dict[str, Any]) -> dict[str, Any]:
    """Raises TriggerError."""
    watch = raw.get("watch") or "new"
    if watch not in WATCH:
        raise TriggerError("Notion can start a routine with something new in a database, or with a change on a page.")
    return {"kind": "notion", "watch": watch, "url": _url(raw.get("url"), watch)}


def unfinished(trigger: dict[str, Any]) -> bool:
    return not trigger["url"]


def _name(url: str) -> str:
    """The name in the link, such as Launch plan, or ""."""
    last = unquote(urlsplit(url).path.rpartition("/")[2])
    name = " ".join(last[: -len(found)].replace("-", " ").split()) if (found := next(iter(_ID.findall(last.lower())[-1:]), "")) else ""
    return name[:60]


def describe(trigger: dict[str, Any]) -> str:
    """Such as: when something new is in “Leads” in Notion"""
    name = f"“{name}”" if (name := _name(trigger["url"])) else ""
    if trigger["watch"] == "change":
        return f"when {name or 'a page'} changes in Notion"
    return f"when something new is in {name or 'a database'} in Notion"


def _properties(text: str) -> list[str]:
    try:
        found = json.loads(text)
    except ValueError:
        return [text]
    return [f"{k}: {v if isinstance(v, str) else json.dumps(v, ensure_ascii=False)}" for k, v in found.items()] if isinstance(found, dict) else [text]


def _lines(page: dict[str, Any]) -> list[str]:
    """What people wrote on it. The text around that says when it was fetched, so it differs every time."""
    text = str(page.get("text") or "")
    values = re.search(r"<properties>\n?(.*?)\n?</properties>", text, re.DOTALL)
    content = re.search(r"<content>\n?(.*)\n?</content>", text, re.DOTALL)
    if values is None and content is None:
        lines = text.splitlines()[1:]
    else:
        lines = (_properties(values[1]) if values else []) + (content[1].splitlines() if content else [])
    return list(dict.fromkeys(filter(None, (" ".join(line.split()) for line in lines))))


def _mark(line: str) -> str:
    return blake2b(line.encode("utf-8", "replace"), digest_size=6).hexdigest()


def _title(page: dict[str, Any]) -> str:
    return " ".join(str(page.get("title") or "").split())[:200] or "Untitled"


class NotionSource(AppSource):
    app = NOTION
    noun = "Notion change"
    single = True
    tool = "notion_read"

    async def start(self, user_id: str, trigger: dict[str, Any]) -> dict[str, Any]:
        page = await self._fetch(user_id, trigger["url"])
        views = [_id(v) for v in re.findall(r"view://([0-9a-fA-F-]{32,36})", str(page.get("text") or ""))]
        if trigger["watch"] == "change":
            if (page.get("metadata") or {}).get("type", "page") != "page":
                raise TriggerError("That link is a database, not a page. Choose to start when something new is in it.")
            return self._page_state(page) | {"n": 0}
        if not views:
            raise TriggerError("That link is a page, not a database. Choose to start when the page changes, or copy the link of the database itself.")
        wanted = _id(urlsplit(trigger["url"]).query)
        if wanted and wanted not in views:
            raise TriggerError("I can’t find that view of the database. Open it in Notion and copy its link again.")
        view = f"view://{UUID(wanted or views[0])}"
        rows, whole = await self._rows(user_id, view)
        if not whole and not wanted:
            raise TriggerError(
                f"That database shows more than {len(rows)} items, which is too many to follow. In Notion, make a view of it that shows the newest first, "
                "and copy the link of that view."
            )
        return {"view": view, "seen": rows, "n": 0}

    async def look(self, user_id: str, trigger: dict[str, Any], since: datetime, known, state: dict[str, Any] | None) -> Found:
        if state is None:
            return Found(state=await self.start(user_id, trigger))
        ours = await self._own(user_id, since)
        if trigger["watch"] == "change":
            return await self._changed(user_id, trigger, since, state, ours)
        rows, whole = await self._rows(user_id, state["view"])
        seen = set(state["seen"])
        # When not all fit, an old one may come back into view, below the others.
        new = [r for r in rows if r not in seen] if whole else list(takewhile(lambda r: r not in seen, rows))
        after = rows if whole else [*rows, *(r for r in state["seen"] if r not in set(rows))][:MAX_LINES]
        # n counts the looks that found something, so the same row can start it again later, but the same look done twice, after a crash, can't.
        n = state["n"] + bool(new)
        return Found(match=[f"row:{r}:{since.timestamp():.0f}:{n}" for r in new if r not in ours], state={"view": state["view"], "seen": after, "n": n})

    async def _changed(
        self, user_id: str, trigger: dict[str, Any], since: datetime, state: dict[str, Any], ours: dict[str, list[datetime]]
    ) -> Found:
        page = await self._fetch(user_id, trigger["url"])
        after, edited = self._page_state(page) | {"n": state["n"] + 1}, moment(page.get("page_last_edited_at"))
        if after["lines"] == state["lines"] or not self._settled(edited):
            return Found()
        seen = set(state["lines"])
        lines = _lines(page)
        new = [line for line in lines if _mark(line) not in seen]
        if not new or (edited and own(ours.get(_id(str(page.get("url") or trigger["url"]).partition("?")[0]), []), edited)):
            return Found(state=after)
        rest = [line for line in lines if line not in set(new)]
        event = Event(
            title=_title(page),
            text=f"A page the user watches in Notion changed. Only what is under “New or changed” is new. Its link: {trigger['url']}\n"
            + outside_text(
                f"Page: {_title(page)}\nThere before, so not new:\n{cut(chr(10).join(rest), SHOWN_OLD) or '(nothing)'}\n\n"
                f"New or changed:\n{cut(chr(10).join(new), SHOWN_NEW)}"
            ),
        )
        key = f"page:{since.timestamp():.0f}:{after['n']}"
        return Found(match=[key], events={key: event}, state=after)

    async def read(self, user_id: str, key: str) -> Event:
        kind, page = key.split(":")[:2]
        if kind != "row":
            raise TriggerError("That change isn’t kept any more.")
        found = await self._fetch(user_id, str(UUID(page)))
        if not self._settled(moment(found.get("page_last_edited_at"))):
            raise TriggerError("Somebody is still writing it.")  # so it is tried again
        return self._event(found, "This is new in a Notion database the user watches.")

    async def latest(self, user_id: str, trigger: dict[str, Any], skill_id: str) -> Event | None:
        first = "The user is trying this out, so nothing changed yet. Work with this page as it is now."
        if trigger["watch"] == "change":
            page = await self._fetch(user_id, trigger["url"])
            return self._event(page, first)
        rows = (await self.start(user_id, trigger))["seen"]
        if not rows:
            raise TriggerError("That database is empty, so there’s nothing to try it on. Add something to it first.")
        return self._event(await self._fetch(user_id, str(UUID(rows[0]))), first)

    @staticmethod
    def _event(page: dict[str, Any], first: str) -> Event:
        text = "\n".join(_lines(page)) or "(empty)"
        return Event(title=_title(page), text=f"{first} Its link: {page.get('url')}\n" + outside_text(f"Page: {_title(page)}\n{cut(text)}"))

    @staticmethod
    def _page_state(page: dict[str, Any]) -> dict[str, Any]:
        return {"lines": [_mark(line) for line in _lines(page)][:MAX_LINES]}

    @staticmethod
    def _settled(edited: datetime | None) -> bool:
        return edited is None or datetime.now(timezone.utc) - edited > SETTLED

    # ---------- asking ----------

    async def _json(self, user_id: str, tool: str, args: dict[str, Any]) -> dict[str, Any]:
        try:
            answer = json.loads(await self._ask(user_id, tool, args))
        except ValueError:
            answer = None
        if not isinstance(answer, dict):
            raise TriggerError("Notion’s answer couldn’t be read. Try again in a moment.")
        return answer

    async def _fetch(self, user_id: str, page: str) -> dict[str, Any]:
        return await self._json(user_id, "notion-fetch", {"id": page})

    async def _rows(self, user_id: str, view: str) -> tuple[list[str], bool]:
        """(the ids of what the view shows, whether that is all of it). Reading a view doesn't use up the allowance Notion's smaller plans have."""
        found: dict[str, None] = {}
        cursor = None
        for _page in range(PAGES):
            data = {"mode": "view", "view_url": view, "page_size": PAGE, **({"start_cursor": cursor} if cursor else {})}
            answer = await self._json(user_id, "notion-query-data-sources", {"data": data})
            if not isinstance(answer.get("results"), list):
                raise TriggerError("Notion’s answer couldn’t be read. Try again in a moment.")
            found |= dict.fromkeys(filter(None, (_id(str(r.get("url") or "").partition("?")[0]) for r in answer["results"] if isinstance(r, dict))))
            if not answer.get("has_more"):
                return list(found), True
            if not (cursor := answer.get("next_cursor")):
                break
        return list(found), False
