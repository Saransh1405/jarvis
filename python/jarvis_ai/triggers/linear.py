"""Start a routine when an issue in Linear is made, given to the user, or reaches a status."""

import json
from datetime import datetime, timedelta, timezone
from typing import Any

from jarvis_ai.apps.catalog import LINEAR
from jarvis_ai.tools.outside import outside_text
from jarvis_ai.triggers.app import AppSource, cut, moment, own
from jarvis_ai.triggers.base import Event, Found, TriggerError

WATCH = ("new", "assigned", "status")
MAX_NAME, MAX_PHRASES, MAX_PHRASE = 80, 10, 80
PAGE, PAGES = 50, 10  # of issues in one look, newest change first
BATCH = 25  # issues opened with one call
TRY_DAYS = 30
_SHOWN = ("identifier", "title", "url", "status", "priority", "assignee", "creator", "team", "project", "dueDate", "labels", "createdAt",
          "description", "comments")


def _line(raw: Any, limit: int) -> str:
    return " ".join(str(raw or "").split())[:limit].strip()


def tidy(raw: dict[str, Any]) -> dict[str, Any]:
    """Raises TriggerError."""
    watch = raw.get("watch") or "new"
    if watch not in WATCH:
        raise TriggerError("Linear can start a routine with a new issue, one assigned to you, or one that reaches a status.")
    status = _line(raw.get("status"), MAX_NAME) if watch == "status" else ""
    if watch == "status" and not status:
        raise TriggerError("Say which status should start it, such as Done.")
    words = list(dict.fromkeys(filter(None, (_line(w, MAX_PHRASE) for w in raw.get("words") or []))))
    if len(words) > MAX_PHRASES:
        raise TriggerError(f"Use at most {MAX_PHRASES} phrases.")
    return {"kind": "linear", "watch": watch, "status": status, "team": _line(raw.get("team"), MAX_NAME), "words": words}


def unfinished(trigger: dict[str, Any]) -> bool:
    return trigger["watch"] == "status" and not trigger["status"]


def describe(trigger: dict[str, Any]) -> str:
    """Such as: when an issue in Linear moves to “Done” in the team Web"""
    text = {
        "new": "when a new issue is made in Linear",
        "assigned": "when an issue in Linear is assigned to you",
        "status": f"when an issue in Linear moves to {f'“{trigger['status']}”' if trigger['status'] else 'a status'}",
    }[trigger["watch"]]
    if trigger["team"]:
        text += f" in the team {trigger['team']}"
    if trigger["words"]:
        text += f" with {' or '.join(f'“{w}”' for w in trigger['words'])} in the title"
    return text


# ---------- Linear's answers ----------


def outline(text: str) -> dict[str, Any]:
    """Linear answers in lines like YAML, one space deeper for each level, but it doesn't quote titles with a colon, so YAML can't read it."""
    lines = text.splitlines()

    def depth(line: str) -> int:
        return len(line) - len(line.lstrip(" "))

    def value(raw: str, i: int, level: int) -> tuple[Any, int]:
        """What comes after a key, or after the dash of a list, at this level. i = the next line."""
        if raw in ("|", "|-", "|+"):
            block = []
            while i < len(lines) and (not lines[i].strip() or depth(lines[i]) > level):
                block.append(lines[i][level + 1 :])
                i += 1
            return "\n".join(block).strip(), i
        if raw:
            if raw[0] in "\"[{" or raw == "null":
                try:
                    return json.loads(raw), i
                except (ValueError, RecursionError):
                    pass
            return raw, i
        while i < len(lines) and not lines[i].strip():
            i += 1
        return node(i, depth(lines[i])) if i < len(lines) and depth(lines[i]) > level else (None, i)

    def node(i: int, level: int) -> tuple[Any, int]:
        found: Any = None
        while i < len(lines):
            line = lines[i].strip()
            if not line:
                i += 1
                continue
            if depth(lines[i]) != level:
                break
            if line == "-" or line.startswith("- "):
                found = [] if found is None else found
                item, i = value(line[1:].strip(), i + 1, level)
                if isinstance(found, list):
                    found.append(item)
                continue
            key, colon, rest = line.partition(":")
            if not colon:
                i += 1
                continue
            found = {} if found is None else found
            item, i = value(rest.strip(), i + 1, level)
            if isinstance(found, dict):
                found[key] = item
        return found, i

    try:
        whole = json.loads(text)
    except (ValueError, RecursionError):
        try:
            whole = node(0, 0)[0]
        except RecursionError:
            whole = None
    return whole if isinstance(whole, dict) else {}


def _items(answer: Any, name: str) -> list[dict[str, Any]]:
    """A list in an answer. A longer one is wrapped: a page and its items."""
    found = answer.get(name) if isinstance(answer, dict) else None
    if isinstance(found, dict):
        found = found.get("items")
    return [x for x in found or [] if isinstance(x, dict)] if isinstance(found, list) else []


def _has(issue: dict[str, Any], name: str, *parts: str) -> set[str]:
    """What people may call the team or person of an issue."""
    about = issue.get(name)
    return {str(about.get(p) or "").casefold() for p in parts} - {""} if isinstance(about, dict) else set()


def _fits(trigger: dict[str, Any], issue: dict[str, Any]) -> bool:
    title = str(issue.get("title") or "").casefold()
    return (
        (not trigger["team"] or trigger["team"].casefold() in _has(issue, "team", "name", "key"))
        and (not trigger["words"] or any(w.casefold() in title for w in trigger["words"]))
        and (trigger["watch"] != "status" or str(issue.get("status") or "").casefold() == trigger["status"].casefold())
    )


def _changed_at(issue: dict[str, Any]) -> datetime:
    return moment(issue.get("updatedAt")) or datetime.now(timezone.utc)


class LinearSource(AppSource):
    app = LINEAR
    noun = "issue"
    single = False
    tool = "linear_list_issues"

    async def start(self, user_id: str, trigger: dict[str, Any]) -> dict[str, Any] | None:
        teams = outline(await self._ask(user_id, "ListTeams", {}))
        known = _items(teams, "teams")
        if trigger["team"]:
            known = [t for t in known if trigger["team"].casefold() in {str(t.get(k) or "").casefold() for k in ("name", "key")}]
            if not known and str((teams.get("page") or {}).get("hasMore")).lower() != "true":
                names = ", ".join(str(t.get("name")) for t in _items(teams, "teams")[:10])
                raise TriggerError(f"Linear has no team called “{trigger['team']}”. It has: {names or 'none you can open'}.")
        if trigger["watch"] == "status":
            await self._check_status(user_id, trigger["status"], known)
            if recent := (await self._list(user_id, {}, 1))[0]:  # so that a problem shows now, not when an issue moves
                self._reached(await self._open(user_id, recent[:1], ("stateHistory",)), recent[0]["id"])
        if trigger["watch"] != "assigned":
            return None
        me = outline(await self._ask(user_id, "GetCurrentUser", {})).get("user") or {}
        if not me.get("id"):
            raise TriggerError("Linear didn’t say who you are there. Try again in a moment.")
        mine = await self._pages(user_id, {"filter": {"assignee": {"$is": "current"}}})
        return {"me": me["id"], "mine": [i["id"] for i in mine]}

    async def look(self, user_id: str, trigger: dict[str, Any], since: datetime, known, state: dict[str, Any] | None) -> Found:
        if trigger["watch"] == "assigned" and state is None:
            return Found(state=await self.start(user_id, trigger))
        recent = await self._pages(user_id, {}, since)
        if not recent:
            return Found()
        recent.reverse()  # oldest first
        ours = await self._own(user_id, since)
        if trigger["watch"] == "assigned":
            return self._assigned(trigger, recent, ours, state)
        fits, found = [i for i in recent if _fits(trigger, i)], Found()
        if trigger["watch"] == "new":
            seen = await known([f"new:{i['id']}" for i in fits])
            fits = [i for i in fits if f"new:{i['id']}" not in seen]
            about = await self._open(user_id, fits, ("createdAt",))
        else:
            about = await self._open(user_id, fits, ("stateHistory",))
        for issue in fits:
            if issue["id"] not in about:
                continue  # deleted just now
            if trigger["watch"] == "new":
                at, key = moment(about[issue["id"]].get("createdAt")), f"new:{issue['id']}"
                if at is None:
                    raise TriggerError("Linear didn’t say when an issue was made.")
            else:
                at = self._reached(about, issue["id"])
                key = f"status:{issue['id']}:{at.isoformat()}"
            wanted = at >= since and not own(ours.get(issue["id"].replace("-", ""), []), at)
            (found.match if wanted else found.skip).append(key)
        return found

    @staticmethod
    def _assigned(trigger: dict[str, Any], recent: list[dict[str, Any]], ours: dict[str, list[datetime]], state: dict[str, Any]) -> Found:
        """Linear doesn't say when somebody got an issue, so it is compared with the ones the user had."""
        mine, found = dict.fromkeys(state["mine"]), []
        for issue in recent:
            if str(state["me"]).casefold() not in _has(issue, "assignee", "id"):
                mine.pop(issue["id"], None)
            elif issue["id"] not in mine:
                mine[issue["id"]] = None
                if _fits(trigger, issue) and issue["id"].replace("-", "") not in ours:
                    found.append(f"assigned:{issue['id']}:{issue.get('updatedAt')}")
        return Found(match=found, state={"me": state["me"], "mine": list(mine)[-PAGE * PAGES * 2 :]})

    async def read(self, user_id: str, key: str) -> Event:
        watch, issue = key.split(":")[:2]
        first = {"new": "This issue was just made in Linear.", "assigned": "This issue in Linear was just assigned to the user.",
                 "status": "This issue in Linear just reached the status it has now."}[watch]
        return await self._event(user_id, issue, first)

    async def latest(self, user_id: str, trigger: dict[str, Any], skill_id: str) -> Event | None:
        since = datetime.now(timezone.utc) - timedelta(days=TRY_DAYS)
        mine = {"filter": {"assignee": {"$is": "current"}}} if trigger["watch"] == "assigned" else {}
        issue = next((i for i in await self._pages(user_id, mine, since, 4) if _fits(trigger, i)), None)
        return await self._event(user_id, issue["id"], "The user is trying this out on this issue from Linear.") if issue else None

    async def _event(self, user_id: str, issue: str, first: str) -> Event:
        text = await self._retrieve(user_id, "Issue", [issue], _SHOWN)
        about = next(iter(_items(outline(text), "entities")), None)
        if about is None:
            raise TriggerError("That issue isn’t in Linear any more.")
        key = str(about.get("identifier") or "")
        return Event(
            title=_line(f"{key} {about.get('title') or ''}", 200) or "Issue",
            text=f"{first} Its key: {key}\n" + outside_text(cut(text)),
        )

    # ---------- asking ----------

    async def _list(self, user_id: str, args: dict[str, Any], limit: int = PAGE, skip: int = 0) -> tuple[list[dict[str, Any]], bool]:
        """(issues, whether there are more)"""
        sent = {"view": {"type": "All"}, "orderBy": "updatedAt", "limit": limit, **args, **({"skip": skip} if skip else {})}
        answer = outline(await self._ask(user_id, "ListIssues", sent))
        if "issues" not in answer:
            raise TriggerError("Linear’s answer couldn’t be read. Try again in a moment.")
        issues = [i for i in _items(answer, "issues") if i.get("id") and str(i.get("trashed")).lower() != "true"]
        return issues, str((answer.get("page") or {}).get("hasMore")).lower() == "true"

    async def _pages(self, user_id: str, args: dict[str, Any], since: datetime | None = None, pages: int = PAGES) -> list[dict[str, Any]]:
        """The ones that changed since then, newest change first."""
        found: dict[str, dict[str, Any]] = {}
        for page in range(pages):
            issues, more = await self._list(user_id, args, skip=page * PAGE)
            fresh = [i for i in issues if since is None or _changed_at(i) >= since]
            for issue in fresh:
                found.setdefault(issue["id"], issue)
            if not more or len(fresh) < len(issues):
                break
        return list(found.values())

    async def _retrieve(self, user_id: str, kind: str, ids: list[str], fields: tuple[str, ...]) -> str:
        return await self._ask(user_id, "RetrieveEntities", {
            "entities": [{"type": kind, "id": id} for id in ids], "selectByType": {kind: dict.fromkeys(fields, True)},
        })

    async def _open(self, user_id: str, issues: list[dict[str, Any]], fields: tuple[str, ...]) -> dict[str, dict[str, Any]]:
        found: dict[str, dict[str, Any]] = {}
        for i in range(0, len(issues), BATCH):
            answer = outline(await self._retrieve(user_id, "Issue", [x["id"] for x in issues[i : i + BATCH]], fields))
            found |= {x["id"]: x for x in _items(answer, "entities") if x.get("id")}
        return found

    @staticmethod
    def _reached(about: dict[str, dict[str, Any]], issue: str) -> datetime:
        """When it got the status it has now."""
        times = [at for x in _items(about.get(issue), "stateHistory") if (at := moment(x.get("startedAt")))]
        if not times:
            raise TriggerError("Linear didn’t say when an issue changed its status.")
        return max(times)

    async def _check_status(self, user_id: str, status: str, teams: list[dict[str, Any]]) -> None:
        ids = [t["id"] for t in teams if t.get("id")][:BATCH]
        if not ids:
            return
        found = _items(outline(await self._retrieve(user_id, "Team", ids, ("name", "issueStates"))), "entities")
        names = list(dict.fromkeys(str(s.get("name")) for t in found for s in _items(t, "issueStates")))
        if names and status.casefold() not in {n.casefold() for n in names}:
            raise TriggerError(f"Linear has no status called “{status}” there. It has: {', '.join(names[:15])}.")
