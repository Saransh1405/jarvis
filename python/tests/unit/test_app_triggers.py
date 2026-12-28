"""Routines that start from Linear and Notion, against servers that answer the way the real ones do."""

import json
from html import escape
from datetime import datetime, timedelta, timezone
from uuid import UUID, uuid4

import pytest
from fastapi.testclient import TestClient
from test_bot_chat import ChatWorld
from test_bots import LLM, tool
from test_builder import MARKET, read
from test_skills import SkillWorld

from jarvis_ai.api.main import app
from jarvis_ai.apps.catalog import APPS, LINEAR, NOTION
from jarvis_ai.apps.service import AppError, AppsService
from jarvis_ai.apps.store import AppConnection, AppsRepository, InMemoryAppsStore
from jarvis_ai.builder.draft import Can, read_draft, system_for
from jarvis_ai.skills import SkillError
from jarvis_ai.tasks.planner import _json_object, looks_further
from jarvis_ai.tasks.routes import task_out
from jarvis_ai.triggers import TriggerError, describe, tidy
from jarvis_ai.triggers.linear import outline
from jarvis_ai.triggers.watcher import TriggerWatcher

ME, ASHA = "60b81c5b-3b02-4f07-9de2-56f0fc40fe44", "21676f05-8d27-4618-9dd1-f3537dc6dcfe"
PLAN = '{"title": "x", "steps": [{"name": "Tell the user"}]}'
LOOK = timedelta(minutes=3)
DB, PAGE, VIEW, DONE = (uuid4() for _ in range(4))


def on_issue(watch="new", **more) -> dict:
    return {"kind": "linear", "watch": watch, "status": "", "team": "", "words": [], **more}


def on_notion(watch="new", url="") -> dict:
    return {"kind": "notion", "watch": watch, "url": url or f"https://www.notion.so/acme/{'Leads' if watch == 'new' else 'Launch-plan'}-{(DB if watch == 'new' else PAGE).hex}"}


class Apps(AppsService):
    """Everything but the network."""

    def __init__(self) -> None:
        super().__init__(InMemoryAppsStore(), {}, encryption_key="MDEyMzQ1Njc4OTAxMjM0NTY3ODkwMTIzNDU2Nzg5MDE=", web_app_url="https://jarvis.example")
        for one in (LINEAR, NOTION):
            self._store.connections["u", one.id] = AppConnection("u", one.id, "me", "")
        self.now, self.down, self.calls = datetime.now(timezone.utc), "", []
        self.issues: dict[str, dict] = {}
        self.rows: dict[str, list[UUID]] = {str(VIEW): [], str(DONE): []}
        self.cursors = True
        self.pages: dict[str, dict] = {}
        self.threads: list[list[dict]] = []
        self.shown = 99  # threads in one answer

    # ---------- what people do ----------

    def issue(self, title, team="Web", status="Todo", assignee=None, ago=timedelta(0)) -> str:
        at, id = self.now - ago, str(uuid4())
        self.issues[id] = {"title": title, "team": team, "status": status, "assignee": assignee, "made": at, "at": at, "history": [(status, at)], "n": len(self.issues) + 1}
        return id

    def change(self, id, **more) -> None:
        issue = self.issues[id]
        if more.get("status", issue["status"]) != issue["status"]:
            issue["history"].append((more["status"], self.now))
        issue |= more | {"at": self.now}

    def page(self, id: UUID, title, text, values=None) -> None:
        self.pages[id.hex] = {"title": title, "text": text, "values": values or {}, "at": self.now}

    def row(self, title, text="", *, view=VIEW, first=False, **values) -> UUID:
        id = uuid4()
        self.page(id, title, text, values)
        self.rows[str(view)].insert(0 if first else len(self.rows[str(view)]), id)
        return id

    def comment(self, text, thread=None, mine=True, ago=timedelta(0)) -> str:
        """The number of a thread to answer in it, or None for a new one."""
        if thread is None:
            self.threads.append([])
        said = {"id": str(uuid4()), "text": text, "mine": mine, "at": self.now - ago}
        self.threads[-1 if thread is None else thread].append(said)
        return said["id"]

    # ---------- how the apps answer ----------

    async def _call(self, user_id, one, remote, sent, reads) -> str:
        self.calls.append(remote)
        if self.down:
            raise AppError(self.down)
        return {"linear": self._linear, "notion": self._notion}[one.id](remote, sent)

    @staticmethod
    def _iso(at) -> str:
        return at.isoformat(timespec="milliseconds").replace("+00:00", "Z")

    def _lines(self, id, issue, extra=()) -> str:
        said = [f"id: {id}", f"updatedAt: {self._iso(issue['at'])}", f"title: {issue['title']}", f"identifier: WEB-{issue['n']}", f"status: {issue['status']}",
                "priority: No priority", "team:", " id: e6ff9f29-aafb-47dc-a5ed-1c250f88182a", f" name: {issue['team']}", " key: " + issue["team"][:3].upper()]
        if issue["assignee"]:
            said += ["assignee:", f" id: {issue['assignee']}", " name: Someone"]
        return "\n".join(f"  {line}" for line in [*said, "trashed: false", "labels: []", *extra])

    def _linear(self, remote, sent) -> str:
        if remote == "GetCurrentUser":
            return f"user:\n id: {ME}\n name: Me"
        if remote == "ListTeams":
            return "totalCount: 1\npage:\n offset: 0\n count: 1\n hasMore: false\nteams:\n -\n  id: e6ff9f29-aafb-47dc-a5ed-1c250f88182a\n  name: Web\n  key: WEB"
        if remote == "ListIssues":
            mine = sent.get("filter") == {"assignee": {"$is": "current"}}
            every = sorted(((i, x) for i, x in self.issues.items() if not mine or x["assignee"] == ME), key=lambda p: p[1]["at"], reverse=True)
            skip, limit = sent.get("skip", 0), sent["limit"]
            some = every[skip : skip + limit]
            head = f"page:\n offset: {skip}\n count: {len(some)}\n hasMore: {str(len(every) > skip + limit).lower()}\n"
            return head + ("issues:\n" + "\n".join(f" -\n{self._lines(i, x)}" for i, x in some) if some else "issues: []")
        assert remote == "RetrieveEntities"
        kind = sent["entities"][0]["type"]
        if kind == "Team":
            states = "\n".join(f"   -\n    id: {n}\n    name: {name}" for n, name in enumerate(("Todo", "In Progress", "Done")))
            return f"entities:\n -\n  id: e6ff9f29-aafb-47dc-a5ed-1c250f88182a\n  type: Team\n  issueStates:\n{states}\n  entityName: Team"
        found = []
        for asked in sent["entities"]:
            if (issue := self.issues.get(asked["id"])) is None:
                continue
            extra, fields = [], sent["selectByType"]["Issue"]
            if "createdAt" in fields:
                extra.append(f"createdAt: {self._iso(issue['made'])}")
            if "stateHistory" in fields:
                extra.append("stateHistory:")
                for n, (status, at) in enumerate(issue["history"]):
                    ended = self._iso(issue["history"][n + 1][1]) if n + 1 < len(issue["history"]) else "null"
                    extra += [" -", "  state:", f"   id: {n}", f"   name: {status}", f"  startedAt: {self._iso(at)}", f"  endedAt: {ended}"]
            if "description" in fields:
                extra += ["description: |", " Steps:", " ", "   title: not this", " status: nor this"]
            found.append(f" -\n{self._lines(asked['id'], issue, extra)}")
        return "entities:\n" + "\n".join(found) if found else "entities: []"

    def _notion(self, remote, sent) -> str:
        if remote == "notion-query-data-sources":
            data = sent["data"]
            assert data["mode"] == "view"  # the others use up an allowance on smaller plans
            rows, at = self.rows[data["view_url"].removeprefix("view://")], int(data.get("start_cursor") or 0)
            more = len(rows) > at + data["page_size"]
            some = [{"Name": self.pages[r.hex]["title"], "url": f"https://app.notion.com/p/{r.hex}"} for r in rows[at : at + data["page_size"]]]
            return json.dumps({"results": some, "has_more": more, **({"next_cursor": str(at + data["page_size"])} if more and self.cursors else {})})
        if remote == "notion-get-comments":
            assert sent["page_id"] == PAGE.hex
            names = [f"discussion://{PAGE}/{PAGE}/{UUID(int=n)}" for n in range(len(self.threads))]
            chosen = [n for n, name in enumerate(names) if sent.get("discussion_id", name) == name]
            said = f'<discussions total-count="{len(chosen)}" shown-count="{min(len(chosen), self.shown)}">\n'
            for n in chosen[: self.shown]:
                said += f'<discussion id="{names[n]}" comment-count="{len(self.threads[n])}" resolved="false" type="comment" context="page">\n'
                for c in self.threads[n]:
                    by = 'by-you="true"' if c["mine"] else ""
                    said += f'<comment id="{c["id"]}" url="https://app.notion.com/p/{PAGE.hex}?d=1&amp;pvs=42" user-url="user://1/a@example.com" datetime="{self._iso(c["at"])}" {by}>{escape(c["text"], quote=False)}</comment>\n'
                said += "</discussion>\n"
            said += "".join(f'<omitted-discussion id="{names[n]}"/>\n' for n in chosen[self.shown :])
            return json.dumps({"suggested_edits_status": "upgrade_required", "text": f"{said}</discussions>"})
        assert remote == "notion-fetch"
        id = sent["id"].partition("?")[0][-36:].replace("-", "")[-32:]
        if id == DB.hex:
            text = f'as of {datetime.now()}\n<database url="x">\n<data-source url="collection://{uuid4()}">\n<view url="view://{VIEW}">\n<view url="view://{DONE}">\n</database>'
            return json.dumps({"metadata": {"type": "database"}, "title": "Leads", "url": sent["id"], "text": text})
        if id not in self.pages:
            raise AppError("Notion didn’t accept that: not found")
        page, url = self.pages[id], f"https://app.notion.com/p/{id}"
        text = (f'Here is the result of "fetch" as of {datetime.now()}:\n<page url="{url}">\n<ancestor-path></ancestor-path>\n<properties>\n'
                f'{json.dumps({"title": page["title"], **page["values"]})}\n</properties>\n<iconMetadata>null</iconMetadata>\n<content>\n{page["text"]}\n</content>\n</page>')
        return json.dumps({"metadata": {"type": "page"}, "title": page["title"], "url": f"{url}?pvs=204", "text": text, "page_last_edited_at": self._iso(page["at"])})


class AppWorld(SkillWorld):
    def __init__(self, llm: LLM | None = None, **more) -> None:
        super().__init__(llm or LLM(plan=PLAN), **more)
        self.apps = Apps()
        for kind in ("linear", "notion"):
            self.skills.sources[kind]._apps = self.apps
        self.watcher = TriggerWatcher(self.skill_store, skills=self.skills, bots=self.bots, sources=self.skills.sources)

    async def watch(self, trigger, **more):
        return await self.skills.create("u", more.pop("bot_id", None), name=more.pop("name", "Watch"), instructions="Sum it up", trigger=trigger, **more)

    async def look(self, later=LOOK) -> list[str]:
        """The titles of what started in this look."""
        before = len(await self.tasks.list("u"))
        self.apps.now += later
        await self.watcher.check_due(self.apps.now)
        await self.dispatch.drain()
        tasks = await self.tasks.list("u")
        return [t.title for t in tasks[: len(tasks) - before]]


@pytest.fixture
def w(monkeypatch) -> AppWorld:
    """Its clock only moves when it looks."""
    world = AppWorld()

    class Clock(datetime):
        @classmethod
        def now(cls, tz=None):
            return world.apps.now if tz else datetime.now()

    for name in ("triggers.notion", "triggers.linear", "apps.store", "skills.service"):
        monkeypatch.setattr(f"jarvis_ai.{name}.datetime", Clock)
    return world


# ---------- Linear ----------


def test_what_to_watch_in_linear() -> None:
    made = tidy({"kind": "linear", "watch": "status", "status": " Done ", "team": "Web", "words": ["bug", "bug", ""]})
    assert made == on_issue("status", status="Done", team="Web", words=["bug"]) and tidy(made) == made
    assert describe(made) == "when an issue in Linear moves to “Done” in the team Web with “bug” in the title"
    assert describe(on_issue("assigned")) == "when an issue in Linear is assigned to you"
    assert tidy(on_issue(status="Done"))["status"] == ""
    for bad in (on_issue("status"), on_issue("gone")):
        with pytest.raises(TriggerError):
            tidy(bad)


def test_reading_linears_lines() -> None:
    text = 'page:\n hasMore: false\nissues:\n -\n  id: a\n  title: Fix: "login": again\n  description: |\n   id: not this\n   \n   - nor this\n  labels:\n   - bug\n  team: null\n -\n  id: b\n  title: "Quoted: yes"\n  labels: []'
    assert outline(text) == {
        "page": {"hasMore": "false"},
        "issues": [
            {"id": "a", "title": 'Fix: "login": again', "description": "id: not this\n\n- nor this", "labels": ["bug"], "team": None},
            {"id": "b", "title": "Quoted: yes", "labels": []},
        ],
    }
    assert outline('{"issues": []}') == {"issues": []}
    for odd in ("", "- a\nb: c", "just words", "a:\n" + "".join(" " * n + "a:\n" for n in range(1, 3000)), "[" * 9000):
        assert isinstance(outline(odd), dict)


@pytest.mark.asyncio
async def test_a_new_issue_starts_it_once(w) -> None:
    old = w.apps.issue("Old one", ago=timedelta(days=9))
    skill = await w.watch(on_issue(words=["login", "old"]))
    assert await w.look() == []
    w.apps.issue("Login: fails on phones")
    w.apps.issue("Something else")
    w.apps.change(old, title="Old one, renamed")
    assert await w.look() == ["Watch: WEB-2 Login: fails on phones"]
    assert await w.look() == [] and (await w.one(skill)).last_error is None
    [task] = await w.tasks.list("u")
    assert "Its key: WEB-2" in task.input and "title: not this" in task_out(task).input
    for n in range(120):  # more than one page
        w.apps.issue(f"login {n}")
    assert len(await w.look()) == 9  # and the one before: 10 an hour


@pytest.mark.asyncio
async def test_an_issue_given_to_the_user(w) -> None:
    mine, free = w.apps.issue("Mine already", assignee=ME, ago=timedelta(days=60)), w.apps.issue("Free", ago=timedelta(days=60))
    await w.watch(on_issue("assigned"))
    w.apps.change(mine, title="Mine, renamed")
    w.apps.change(free, assignee=ASHA)
    assert await w.look() == []
    w.apps.change(free, assignee=ME)
    assert await w.look() == ["Watch: WEB-2 Free"]
    w.apps.change(free, title="Free, renamed")
    assert await w.look() == []
    w.apps.change(free, assignee=None)
    assert await w.look() == []
    w.apps.change(free, assignee=ME)
    assert await w.look() == ["Watch: WEB-2 Free, renamed"]


@pytest.mark.asyncio
async def test_an_issue_reaching_a_status(w) -> None:
    done, todo = w.apps.issue("Done long ago", status="Done", ago=timedelta(days=5)), w.apps.issue("Fix it", ago=timedelta(days=5))
    await w.watch(on_issue("status", status="done", team="web"))
    w.apps.change(done, title="Done long ago, renamed")
    w.apps.change(todo, status="In Progress")
    assert await w.look() == []
    w.apps.change(todo, status="Done")
    assert await w.look() == ["Watch: WEB-2 Fix it"]
    w.apps.change(todo, title="Fix it now")
    assert await w.look() == []
    w.apps.change(todo, status="Todo")
    await w.look()
    w.apps.change(todo, status="Done")
    assert await w.look() == ["Watch: WEB-2 Fix it now"]


@pytest.mark.asyncio
async def test_a_wrong_team_or_status_is_said_when_it_is_turned_on(w) -> None:
    with pytest.raises(SkillError, match="no team called “Sales”. It has: Web"):
        await w.watch(on_issue(team="Sales"))
    with pytest.raises(SkillError, match="no status called “Shipped” there. It has: Todo, In Progress, Done"):
        await w.watch(on_issue("status", status="Shipped"))
    assert await w.skills.list("u") == []


@pytest.mark.asyncio
async def test_trying_it_and_losing_the_connection(w) -> None:
    skill = await w.watch(on_issue("assigned"), paused=True)
    with pytest.raises(SkillError, match="No issue like that"):
        await w.skills.run("u", skill.id)
    w.apps.issue("Theirs", assignee=ASHA)
    w.apps.issue("Mine", assignee=ME, ago=timedelta(days=2))
    assert (await w.skills.run("u", skill.id)).title == "Watch: WEB-2 Mine"
    await w.skills.update("u", skill.id, paused=False)
    w.apps.down = "Couldn’t reach Linear. Try again in a moment."
    assert await w.look() == [] and (await w.one(skill)).last_error is None  # it is only having a moment
    w.apps.down = ""
    w.apps.issue("Came in the meantime", assignee=ME)
    del w.apps._store.connections["u", "linear"]
    await w.look()
    assert (await w.one(skill)).last_error == "Jarvis can’t see your Linear. Connect it in Apps. Then this routine carries on by itself."
    w.apps._store.connections["u", "linear"] = AppConnection("u", "linear", "me", "")
    assert await w.look(timedelta(minutes=16)) == ["Watch: WEB-3 Came in the meantime"]
    assert (await w.one(skill)).last_error is None


# ---------- Notion ----------


def test_what_to_watch_in_notion() -> None:
    made = tidy({"kind": "notion", "watch": "new", "url": f" www.notion.so/acme/Hot-Leads-{DB.hex}?v={VIEW.hex}&pvs=4#x "})
    assert made == on_notion(url=f"https://www.notion.so/acme/Hot-Leads-{DB.hex}?v={VIEW.hex}") and tidy(made) == made
    assert describe(made) == "when something new is in “Hot Leads” in Notion"
    peek = tidy(on_notion("change", f"https://www.notion.so/acme/{DB.hex}?v={VIEW.hex}&p={PAGE.hex}&pm=s"))
    assert peek["url"].endswith(PAGE.hex) and describe(peek) == "when a page changes in Notion"
    assert describe(on_notion("change", f"https://app.notion.com/p/{PAGE}")) == "when a page changes in Notion"
    talk = tidy(on_notion("comment", f"https://app.notion.com/p/Plan-{PAGE.hex}?d={VIEW.hex}&pvs=42"))
    assert talk["url"].endswith(PAGE.hex) and describe(talk) == "when someone comments on “Plan” in Notion"
    for bad in ("", "https://notion.so/", f"https://evilnotion.so/{DB.hex}", f"https://notion.so.evil.example/{DB.hex}", f"ftp://notion.so/{DB.hex}", "https://example.com/x"):
        with pytest.raises(TriggerError):
            tidy({"kind": "notion", "url": bad})


@pytest.mark.asyncio
async def test_something_new_in_a_database_starts_it_once_it_is_written(w) -> None:
    w.apps.row("Old lead")
    skill = await w.watch(on_notion())
    assert await w.look() == []
    new = w.apps.row("Rao Offices", "Wants 120 chairs", Status="New")
    w.apps.pages[new.hex]["at"] += LOOK  # still typing at the next look
    assert await w.look() == [] and await w.look() == ["Watch: Rao Offices"]
    [task] = await w.tasks.list("u")
    shown = task_out(task).input
    assert "Status: New" in shown and "Wants 120 chairs" in shown and "ancestor" not in shown and new.hex in task.input
    w.apps.page(new, "Rao Offices", "Changed")
    w.apps.rows[str(VIEW)].reverse()
    assert await w.look() == [] and (await w.one(skill)).last_error is None


@pytest.mark.asyncio
async def test_entering_one_view_counts_every_time(w) -> None:
    row = w.apps.row("Order 7")
    await w.watch(on_notion(url=f"https://www.notion.so/Orders-{DB.hex}?v={DONE.hex}"))
    assert await w.look() == []
    w.apps.rows[str(DONE)] = [row]
    assert await w.look() == ["Watch: Order 7"]
    w.apps.rows[str(DONE)] = []
    assert await w.look() == []
    w.apps.rows[str(DONE)] = [row]
    assert await w.look() == ["Watch: Order 7"]


@pytest.mark.asyncio
async def test_a_large_database(w) -> None:
    for n in range(250):
        w.apps.row(f"Row {n}")
    first = await w.watch(on_notion(), name="All")
    w.apps.row("Last")
    assert await w.look() == ["All: Last"]
    await w.skills.delete("u", first.id)
    w.apps.cursors = False  # only the first hundred can be read
    with pytest.raises(SkillError, match="shows more than 100 items"):
        await w.watch(on_notion())
    await w.watch(on_notion(url=f"https://www.notion.so/{DB.hex}?v={VIEW.hex}"))
    w.apps.rows[str(VIEW)].pop(3)  # so an old one comes into view
    w.apps.row("Newest", first=True)
    assert await w.look() == ["Watch: Newest"]


@pytest.mark.asyncio
async def test_a_page_that_changes(w) -> None:
    w.apps.page(PAGE, "Launch plan", "Ship in May\n- [ ] Book the hall", {"Status": "Draft"})
    w.apps.now += LOOK
    await w.watch(on_notion("change"))
    assert await w.look() == []
    w.apps.page(PAGE, "Launch plan", "Ship in June\n- [ ] Book the hall", {"Status": "Final"})
    assert await w.look() == ["Watch: Launch plan"]
    for text in ("Ship in May", "Ship in June"):  # there and back counts too
        w.apps.page(PAGE, "Launch plan", f"{text}\n- [ ] Book the hall", {"Status": "Final"})
        assert await w.look() == ["Watch: Launch plan"]
    w.apps.page(PAGE, "Launch plan", "Ship in July\n- [ ] Book the hall", {"Status": "Closed"})
    assert await w.look() == ["Watch: Launch plan"]
    said = (await w.tasks.list("u"))[0].input
    before, new = said.split("New or changed:")
    assert "Ship in July" in new and "Status: Closed" in new and "Book the hall" not in new and "Book the hall" in before
    w.apps.page(PAGE, "Launch plan", "Ship in July", {"Status": "Closed"})  # only taken away
    assert await w.look() == []
    w.apps.page(PAGE, "Launch plan", "Ship in July\nHalf a sen", {"Status": "Closed"})
    assert await w.look(timedelta(seconds=60)) == []
    w.apps.page(PAGE, "Launch plan", "Ship in July\nHalf a sentence more", {"Status": "Closed"})
    assert len(await w.look()) == 1
    assert "Half a sentence more" in (await w.tasks.list("u"))[0].input


@pytest.mark.asyncio
async def test_a_line_that_only_moved_is_not_new(w) -> None:
    w.apps.page(PAGE, "Jarvis test", "Changed from chat.\nAdded at the end.")
    w.apps.now += LOOK
    await w.watch(on_notion("change"))
    w.apps.page(PAGE, "Jarvis test", "Changed from chat.\n<p>\nAdded at the end.<br />did it work\n</p>\n<p />\nOne more")
    assert await w.look() == ["Watch: Jarvis test"]
    assert "New or changed:\ndid it work\nOne more\n[End" in (await w.tasks.list("u"))[0].input


@pytest.mark.asyncio
async def test_the_wrong_kind_of_link_is_said(w) -> None:
    w.apps.page(PAGE, "Launch plan", "x")
    with pytest.raises(SkillError, match="is a page, not a database"):
        await w.watch(on_notion("new", f"https://www.notion.so/{PAGE.hex}"))
    with pytest.raises(SkillError, match="is a database, not a page"):
        await w.watch(on_notion("change", f"https://www.notion.so/{DB.hex}"))
    with pytest.raises(SkillError, match="can’t find that view"):
        await w.watch(on_notion(url=f"https://www.notion.so/{DB.hex}?v={PAGE.hex}"))
    empty = await w.watch(on_notion(), paused=True)
    with pytest.raises(SkillError, match="database is empty"):
        await w.skills.run("u", empty.id)
    w.apps.row("One", "text")
    assert (await w.skills.run("u", empty.id)).title == "Watch: One"


@pytest.mark.asyncio
async def test_a_comment_on_a_page(w) -> None:
    w.apps.page(PAGE, "Launch plan", "Ship in May")
    w.apps.comment("Old one", ago=timedelta(days=1))
    skill = await w.watch(on_notion("comment"))
    assert await w.look() == []
    w.apps.page(PAGE, "Launch plan", "Ship in June")  # a change of the text isn't a comment
    assert await w.look() == []
    w.apps.comment("Is <May> & June ok?", mine=False)
    w.apps.comment("A reply", thread=0)
    assert await w.look() == ["Watch: Launch plan"] * 2
    texts = [t.input for t in await w.tasks.list("u")]
    asked, reply = (next(t for t in texts if s in t.split("Before it")[0]) for s in ("Someone else: Is <May> & June ok?", "The user: A reply"))
    assert "thread:\n(nothing)" in asked and "Ship in June" in asked and "thread:\nThe user: Old one" in reply
    w.apps.threads.insert(0, [{"id": str(uuid4()), "text": "Opened again", "mine": False, "at": w.apps.now - timedelta(days=3)}])
    assert await w.look() == [] == await w.look() and (await w.one(skill)).last_error is None


@pytest.mark.asyncio
async def test_a_comment_by_jarvis_starts_nothing(w) -> None:
    w.apps.page(PAGE, "Launch plan", "x")
    await w.watch(on_notion("comment"))
    w.apps.now += LOOK
    made = w.apps.comment("By Jarvis")
    await w.apps._remember("u", NOTION, f"{made} {PAGE}")
    w.apps.now += timedelta(seconds=20)
    w.apps.comment("Thanks", thread=0)  # the user, right after
    assert await w.look() == ["Watch: Launch plan"] and "Thanks" in (await w.tasks.list("u"))[0].input.split("Before it")[0]
    w.apps.comment("By Jarvis again")
    await w.apps._remember("u", NOTION, str(PAGE))  # its own id wasn't told
    assert await w.look() == []


@pytest.mark.asyncio
async def test_a_page_with_many_comments(w) -> None:
    w.apps.page(PAGE, "Launch plan", "x")
    for n in range(5):
        w.apps.comment(f"Thread {n}", ago=timedelta(days=1))
    w.apps.shown = 2
    first = await w.watch(on_notion("comment"))
    w.apps.comment("In a thread that is left out", thread=4)
    assert await w.look() == ["Watch: Launch plan"]
    await w.skills.delete("u", first.id)
    for n in range(20):
        w.apps.comment(f"More {n}")
    with pytest.raises(SkillError, match="too many open comments"):
        await w.watch(on_notion("comment"))


@pytest.mark.asyncio
async def test_trying_it_on_a_comment(w) -> None:
    w.apps.page(PAGE, "Launch plan", "x")
    skill = await w.watch(on_notion("comment"), paused=True)
    with pytest.raises(SkillError, match="no open comments"):
        await w.skills.run("u", skill.id)
    w.apps.comment("First")
    w.apps.comment("Before", ago=timedelta(days=1))
    assert "The user: First" in (await w.skills.run("u", skill.id)).input
    with pytest.raises(SkillError, match="is a database, not a page"):
        await w.watch(on_notion("comment", f"https://www.notion.so/{DB.hex}"), name="Other")


# ---------- both ----------


@pytest.mark.asyncio
async def test_what_jarvis_does_itself_starts_nothing(w) -> None:
    await w.watch(on_issue(), name="Issues")
    await w.watch(on_notion(), name="Rows")
    w.apps.page(PAGE, "Launch plan", "Hi")
    w.apps.now += LOOK
    await w.watch(on_notion("change"), name="Page")
    for made, one in ((w.apps.issue("By Jarvis"), LINEAR), (w.apps.row("By Jarvis"), NOTION)):
        await w.apps._remember("u", one, f"id: {made}")
    w.apps.page(PAGE, "Launch plan", "Hi\nA summary by Jarvis")
    await w.apps._remember("u", NOTION, f'{{"url": "https://app.notion.com/p/{PAGE.hex}"}}')
    assert await w.look() == [] and await w.look() == []
    w.apps.issue("By Asha")
    w.apps.row("By Asha")
    w.apps.page(PAGE, "Launch plan", "Hi\nA summary by Jarvis\nThanks")
    assert sorted(await w.look()) == ["Issues: WEB-2 By Asha", "Page: Launch plan", "Rows: By Asha"]
    assert "A summary by Jarvis" not in next(t.input for t in await w.tasks.list("u") if t.title.startswith("Page")).split("New or changed:")[1]


@pytest.mark.asyncio
async def test_only_changes_are_remembered() -> None:
    apps, long_ago = Apps(), datetime.now(timezone.utc) - timedelta(days=1)
    tools = {t.name: t for t in NOTION.tools}
    apps._notion = lambda remote, sent: json.dumps({"title": "x", "pages": [{"id": str(VIEW)}]})
    await apps.use("u", NOTION, tools["notion_read"], {"id": str(PAGE)})
    assert await apps.changed("u", NOTION, long_ago) == {}
    await apps.use("u", NOTION, tools["notion_add_text"], {"page_id": f"https://www.notion.so/Plan-{PAGE.hex}", "text": "x"})
    assert set(await apps.changed("u", NOTION, long_ago)) == {PAGE.hex, VIEW.hex}
    assert await apps.changed("u", LINEAR, long_ago) == {} == await apps.changed("other", NOTION, long_ago)


@pytest.mark.asyncio
async def test_a_bot_that_may_not_see_the_app_is_not_started(w) -> None:
    bot = await w.bot()
    with pytest.raises(SkillError, match="isn’t allowed to see your Linear"):
        await w.watch(on_issue(), bot_id=bot)
    await w.bots.update("u", bot, rules={"linear_read": "allow"})
    assert await w.watch(on_issue(), bot_id=bot)


@pytest.mark.asyncio
async def test_not_set_up_or_not_connected() -> None:
    w = SkillWorld(LLM(plan=PLAN))
    with pytest.raises(SkillError, match="Linear isn’t set up on this server yet"):
        await w.skills.create("u", None, name="x", instructions="x", trigger=on_issue())


@pytest.mark.asyncio
async def test_changes_in_postgres(pool=None) -> None:
    import os

    if not (url := os.environ.get("JARVIS_TEST_DATABASE_URL")):
        pytest.skip("needs JARVIS_TEST_DATABASE_URL")
    from jarvis_ai.db import create_pool, run_migrations

    pool = await create_pool(url)
    try:
        await run_migrations(pool)
        store, now, user = AppsRepository(pool), datetime.now(timezone.utc), f"changes-{uuid4()}"
        await store.add_changes(user, "notion", ["a", "b"])
        await store.add_changes(user, "notion", [])
        assert {thing for thing, _ in await store.list_changes(user, "notion", now - timedelta(minutes=1))} == {"a", "b"}
        assert await store.list_changes(user, "linear", now - timedelta(minutes=1)) == []
        assert await store.list_changes(user, "notion", now + timedelta(minutes=1)) == []
        await pool.execute("UPDATE app_changes SET changed_at = now() - interval '3 days' WHERE user_id = $1", user)
        await store.add_changes(user, "notion", ["c"])
        assert await pool.fetchval("SELECT count(*) FROM app_changes WHERE user_id = $1", user) == 1
    finally:
        await pool.close()


@pytest.mark.asyncio
@pytest.mark.parametrize("ask, plan, steps", [
    ("Give me a plan of 3 steps", {"done_when": ["At least 3 steps"], "at_least": 3}, ["Do the work"]),
    ("Give me a plan", {"steps": [{"name": "Sum it up"}, {"name": "Search for causes"}, {"name": "Look up fixes"}]}, ["Do the work"]),
    ("Save a note", {"steps": [{"name": "Save it", "tool": "set_reminder", "arguments": {"message": "x", "due_at": "2030-01-01T09:00:00Z"}}, {"name": "Tell the user"}]}, ["Save it", "Tell the user"]),
])
async def test_what_arrived_is_enough_unless_more_is_asked_for(ask, plan, steps) -> None:
    w = AppWorld(LLM(plan=json.dumps({"title": "x"} | plan)))
    skill = await w.watch(on_issue())
    await w.skills.update("u", skill.id, instructions=ask)
    w.apps.now = datetime.now(timezone.utc) + timedelta(seconds=1)
    w.apps.issue("Login fails")
    await w.look()
    [task] = await w.tasks.list("u")
    assert task.goal is None and [s.name for s in (await w.tasks.get("u", task.id)).steps[1:]] == steps


def test_when_more_is_asked_for() -> None:
    for ask in ("Search the web for the company", "Look up who they are online", "Research the sender"):
        assert looks_further(ask)
    for ask in ("Give me a plan of 3 steps", "Judge how serious it is", "Compare it with the last one"):
        assert not looks_further(ask)


def test_a_comma_too_many_is_forgiven() -> None:
    assert _json_object('{"a": [{"b": "x,] ,}", "c": "\\\\"},], "d": 1,}') == {"a": [{"b": "x,] ,}", "c": "\\"}], "d": 1}
    assert _json_object('{"a": ,, }') is None


def test_a_list_left_open_is_closed() -> None:
    said = json.dumps(MARKET | {"needs": [], "routines": [{"name": "Triage", "instructions": "x", "linear": {"watch": "new"}}], "limits": []})
    d = read_draft(said.replace('}}], "limits"', '}}, "limits"'), "", Can(apps=APPS), may_ask=True)
    assert '}}], "limits"' in said and d.routines[0].trigger == on_issue()


def test_api() -> None:
    with TestClient(app) as client:
        for trigger in (on_issue("status", status="Done"), on_notion()):
            made = client.post("/api/v1/skills", headers={"X-User-ID": f"app-{trigger['kind']}"}, json={"name": "x", "instructions": "x", "trigger": trigger})
            assert made.status_code in (400, 409, 422) and "set up on this server" in made.text  # the test server has no apps
        assert client.post("/api/v1/skills", headers={"X-User-ID": "u"}, json={"name": "x", "instructions": "x", "trigger": on_issue("gone")}).status_code == 422


def test_the_builder_can_choose_them() -> None:
    can = Can(apps=APPS)
    routine = {"name": "Triage", "instructions": "Sum up the issue", "days": [], "time": "", "email": {"from": [], "subject": [], "words": []}, "page": None, "webhook": False}

    def made(said, **more):
        return read(MARKET | {"needs": [], "routines": [routine | more]}, said=said, can=can)

    d = made("when an issue is done tell me", linear={"watch": "status", "status": "Done", "team": "Made up", "words": []}, notion={"watch": "new", "url": ""})
    assert d.routines[0].trigger == on_issue("status", status="Done") and d.rules["linear_read"] == "allow" and d.setup == []
    d = made("when an issue moves", linear={"watch": "status"})
    assert d.routines[0].unfinished and "Say which status in Linear starts “Triage”." in d.setup
    link = on_notion()["url"]
    d = made(f"when a lead comes into {link}?pvs=4, greet them", notion={"watch": "new", "url": link})
    assert d.routines[0].trigger == on_notion() and d.rules["notion_read"] == "allow"
    for said, watch in ((f"when someone adds a lead to {link}", "new"), (f"when {on_notion('change')['url']} changes", "change"), (f"when someone comments on {on_notion('change')['url']} answer it", "comment")):  # what models do
        d = made(said, page={"url": next(x for x in said.split() if "://" in x), "watch": "new"})
        assert d.routines[0].trigger == on_notion(watch) and "web" not in d.setup
    for said, chosen, watch in (
        ("when a row is added to {} post a comment on it", "comment", "new"), ("whenever my team replies in the comments of {} tell me", "change", "comment"),
        ("tell me about new comments on {}", "comment", "comment"), ("when {} changes, comment on it", "change", "change"),
    ):
        d = made(said.format(link), notion={"watch": chosen, "url": link})
        assert d.routines[0].trigger["watch"] == watch, said
    d = made("when a lead comes into my notion", notion={"watch": "new", "url": "https://www.notion.so/" + "a" * 32})
    assert d.routines[0].trigger["url"] == "" and "Give the link of the Notion page or database that starts “Triage”." in d.setup
    assert "in the user's Linear" in system_for(APPS) and '"notion": null, "linear": null}' in system_for(APPS)
    assert "Linear is made" not in system_for(()) and "APP_" not in system_for(()) + system_for(APPS)


@pytest.mark.asyncio
async def test_a_routine_can_be_changed_to_them_by_talking() -> None:
    change = {"wishes": ["x"], "routines": [{"name": "Morning brief", "linear": {"watch": "assigned"}}]}
    w = ChatWorld([tool("change_bot", bot="Market Brief", wish="run it when I get a Linear issue")], change)
    await w.brief()
    assert "After: When an issue in Linear is assigned to you" in str((await w.ask("run it when I get a Linear issue"))["arguments"])
