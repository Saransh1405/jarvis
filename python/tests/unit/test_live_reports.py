"""Live reports: what a block may be, versions, comments, buttons, refreshing, sharing, and the tools."""

import json
import os
from uuid import uuid4

import pytest
import pytest_asyncio
from fastapi.testclient import TestClient

from jarvis_ai.llm.agent_types import AgentTurn
from jarvis_ai.observability.tool_log import redact
from jarvis_ai.reports import InMemoryReports, ReportError, Reports, ReportsRepository
from jarvis_ai.reports.blocks import MOST_POINTS, MOST_ROWS, add, check
from jarvis_ai.reports.service import ReportConflict
from jarvis_ai.tools.context import ToolContext
from jarvis_ai.tools.registry import build_default_registry
from jarvis_ai.tools.report_tools import report_tools
from test_skills import LLM, SkillWorld, tool

CHART = {"type": "chart", "title": "Price", "chart": "line", "unit": "₹", "labels": ["Mon", "Tue"], "series": [{"name": "Tata", "values": ["₹1,200.50", None]}]}
TABLE = {"type": "table", "title": "News", "columns": ["Day", "What"], "rows": [["Mon", "Up"], ["Tue"]]}
TEXT = {"type": "text", "text": "Hello"}


# ---------- blocks ----------


def test_blocks_are_checked() -> None:
    blocks = check([{"type": "heading", "text": " A  b ", "onclick": "x"}, CHART, TABLE, {"type": "numbers", "items": [{"label": "Total", "value": 5}]}])
    assert blocks[0] == {"type": "heading", "text": "A b"}  # nothing it wasn't asked for
    assert blocks[1]["series"] == [{"name": "Tata", "values": [1200.5, None]}]
    assert blocks[2]["rows"] == [["Mon", "Up"], ["Tue", ""]]
    assert blocks[3]["items"] == [{"label": "Total", "value": "5", "note": ""}]
    assert check(json.dumps([TEXT])) == [TEXT]


@pytest.mark.parametrize(("blocks", "words"), [
    ([], "at least one"), ("nope", "list"), ([{"type": "html", "text": "<b>"}], "isn’t a type"), (["x"], "object"),
    ([TEXT] * 41, "up to 40"), ([CHART, {**TABLE, "title": "price"}], "its own title"),
    ([{**CHART, "labels": ["Mon"]}], "2 values for 1 labels"), ([{**CHART, "series": [{"name": "a", "values": ["12 lakh", 1]}]}], "plain number"),
    ([{**CHART, "series": [{"name": "a", "values": [None, None]}]}], "no numbers"), ([{**CHART, "series": [{"name": "a", "values": [float("inf"), 1]}]}], "endless"),
    ([{**CHART, "series": [{"name": "a", "values": [True, 1]}]}], "plain number"), ([{**CHART, "chart": "pie"}], "one of: line, bar"),
    ([{**CHART, "series": [{"name": str(n), "values": [1, 2]} for n in range(7)]}], "up to 6"),
    ([{**TABLE, "rows": [["a", "b", "c"]]}], "one cell"), ([{**TABLE, "rows": [["a"]] * (MOST_ROWS + 1)}], "rows"),
    ([{"title": "Price", "keep": True}], "to keep"), ([{"type": "button", "label": "Go"}], "name of one of your skills"),
    ([{**TABLE, "rows": [["x" * 500, "y" * 500]] * 299, "title": f"T{n}"} for n in range(2)], "too much"),
])
def test_what_is_refused(blocks, words) -> None:
    with pytest.raises(ReportError, match=words):
        check(blocks)


def test_adding_a_row() -> None:
    blocks = check([CHART, TABLE])
    more = add(blocks, "price", ["Wed", "1,300"])
    assert more[0]["labels"] == ["Mon", "Tue", "Wed"] and more[0]["series"][0]["values"] == [1200.5, None, 1300]
    assert add(more, "Price", ["Tue", 7])[0]["series"][0]["values"] == [1200.5, 7, 1300]  # the same day again
    assert blocks[0]["labels"] == ["Mon", "Tue"]
    assert add(blocks, "News", ["Mon", "Up"]) is blocks
    assert add(blocks, "News", ["Wed", "Down"])[1]["rows"][-1] == ["Wed", "Down"]
    for title, row in (("Nope", ["a"]), ("Price", ["Wed"]), ("Price", ["Wed", "x"]), ("News", ["a", "b", "c"]), ("News", "a"), ("Price", ["", 1])):
        with pytest.raises(ReportError):
            add(blocks, title, row)
    for n in range(MOST_POINTS + 5):
        blocks = add(blocks, "Price", [f"day {n}", n])
    assert len(blocks[0]["labels"]) == len(blocks[0]["series"][0]["values"]) == MOST_POINTS and blocks[0]["labels"][-1] == f"day {MOST_POINTS + 4}"


# ---------- the stores ----------


@pytest_asyncio.fixture(params=["memory", "postgres"])
async def store(request):
    if request.param == "memory":
        yield InMemoryReports()
        return
    if not (url := os.environ.get("JARVIS_TEST_DATABASE_URL")):
        pytest.skip("needs JARVIS_TEST_DATABASE_URL")
    from jarvis_ai.db import create_pool, run_migrations

    pool = await create_pool(url)
    await run_migrations(pool)
    await run_migrations(pool)  # every start runs them again
    yield ReportsRepository(pool)
    await pool.close()


@pytest.mark.asyncio
async def test_the_store(store) -> None:
    user, bot = str(uuid4()), str(uuid4())
    row = await store.add(user, None, "Prices", blocks=[TEXT], how="look", task_id="t1")
    assert (row.blocks, row.how, row.version, row.share_key) == ([TEXT], "look", 1, None)
    assert await store.add(user, None, "PRICES", blocks=[TEXT]) is None  # one of each name
    other = await store.add(user, bot, "Prices", blocks=[CHART])
    assert (await store.named(user, None, "prices")).id == row.id and (await store.named(user, bot, "prices")).id == other.id
    assert await store.get("someone", row.id) is None and await store.get(user, "nonsense") is None

    new = await store.write(row, [CHART], "again", "s1", "t2")
    assert (new.version, new.blocks, new.how, new.skill_id, new.task_id) == (2, [CHART], "again", "s1", "t2")
    assert await store.write(row, [TEXT], "", None, None) is None  # someone else was first
    assert [(r.id, r.blocks) for r in await store.list(user)] == [(row.id, []), (other.id, [])]
    assert [r.id for r in await store.for_tasks(user, ["t1", "t2"])] == [row.id] and await store.for_tasks("someone", ["t2"]) == []

    key = str(uuid4())
    assert await store.share("someone", row.id, key) is None and await store.share(user, "nonsense", key) is None
    assert (await store.share(user, row.id, key)).share_key == key
    assert (await store.share(user, row.id, "another")).share_key == key  # one that is on stays the same
    shared = await store.shared(key)
    assert shared.id == row.id and shared.updated_at == new.updated_at
    assert (await store.share(user, row.id, None)).share_key is None and await store.shared(key) is None

    first, second = await store.comment(row.id, "Add Infosys", "Price"), await store.comment(row.id, "Shorter", "")
    await store.done(row.id, [first.id])
    assert [(c.text, c.about, c.done) for c in await store.comments(row.id)] == [("Add Infosys", "Price", True), ("Shorter", "", False)]
    await store.uncomment(row.id, second.id)
    assert len(await store.comments(row.id)) == 1

    await store.delete_for_bot(user, bot)
    assert [r.id for r in await store.list(user)] == [row.id]
    assert not await store.delete("someone", row.id) and await store.delete(user, row.id) and not await store.delete(user, row.id)
    assert await store.comments(row.id) == []


# ---------- the tools ----------


class ReportWorld(SkillWorld):
    def __init__(self, llm: LLM | None = None) -> None:
        super().__init__(llm)
        self.reports = Reports(InMemoryReports(), "https://app.example/")
        self.reports.skills = self.skills
        runner = self.tasks._runner
        self.chat._reports = runner._reports = self.skills._reports = self.bots._reports = self.reports
        for registry in {id(r): r for r in (self.chat.tools, runner._registry)}.values():
            for t in report_tools():
                registry.register(t)

    async def run(self, name: str, ctx: ToolContext | None = None, /, **args) -> str:
        ctx = ctx or ToolContext(user_id="u", reports=self.reports)
        return await build_default_registry(reports=True).run(name, args, ctx)


@pytest.mark.asyncio
async def test_make_read_and_update() -> None:
    w = ReportWorld()
    ctx = ToolContext(user_id="u", reports=w.reports, task_id="t", skill_id="s")
    assert (await w.run("save_report", ctx, name=" “Prices”. ", blocks=[CHART, TABLE], how="From x.com")).startswith("Made the report “Prices”")
    [ref] = ctx.wrote
    assert ref == {"id": ref["id"], "name": "Prices", "url": f"https://app.example/reports/{ref['id']}"} and ctx.made == []
    assert "Added" in await w.run("add_to_report", ctx, name="price", title="Price", row=["Wed", 5])
    assert (await w.run("save_report", name="prices", blocks=[{"title": "Price", "keep": True}, TEXT])).startswith("Updated the report “Prices”")
    row = await w.reports.get("u", ref["id"])
    assert [b["type"] for b in row.blocks] == ["chart", "text"] and row.blocks[0]["labels"] == ["Mon", "Tue", "Wed"]
    assert (row.how, row.skill_id, row.task_id, row.version) == ("From x.com", "s", None, 3)

    text = await w.run("open_report", name="Prices")
    assert "From x.com" in text and "Wed" in text and "comments" not in text
    assert "no report called “x”. You have: “Prices”" in await w.run("open_report", name="x")
    assert "made none yet" in await w.run("open_report", ToolContext(user_id="v", reports=w.reports), name="Prices")
    assert (await w.run("save_report", name="", blocks=[TEXT])).startswith("Error:")
    assert (await w.run("save_report", ToolContext(user_id="u"), name="a", blocks=[TEXT])).startswith("Error:")


@pytest.mark.asyncio
async def test_a_long_one_is_read_back_short() -> None:
    w = ReportWorld()
    await w.run("save_report", name="Log", blocks=[{**TABLE, "rows": [[str(n), f"row {n}."] for n in range(100)]}])
    text = await w.run("open_report", name="Log")
    assert "row 99." in text and "row 60." in text and "row 59." not in text and "60 earlier ones" in text


@pytest.mark.asyncio
async def test_comments_reach_the_bot() -> None:
    w = ReportWorld()
    await w.run("save_report", name="Prices", blocks=[CHART])
    [row] = await w.reports.list("u")
    note = await w.reports.comment("u", row.id, " Add Infosys ", "Price")
    assert f"(comment {note.id}, about “Price”) Add Infosys" in await w.run("open_report", name="Prices")
    assert "Add Infosys" in await w.run("save_report", name="Prices", blocks=[CHART])
    assert "Add Infosys" not in await w.run("save_report", name="Prices", blocks=[CHART], comments_done=[note.id, "x"])
    assert [c.done for c in await w.reports.comments(row)] == [True]
    with pytest.raises(LookupError):
        await w.reports.comment("v", row.id, "Hi")


@pytest.mark.asyncio
async def test_buttons_run_only_their_own_skill() -> None:
    w = ReportWorld()
    button = {"type": "button", "label": "Send it", "skill": "send prices"}
    assert "You have no skills yet" in await w.run("save_report", name="Prices", blocks=[button])
    skill = await w.skills.create("u", None, name="Send prices", instructions="Email the prices")
    other = await w.skills.create("u", None, name="Other", instructions="Other")
    assert (await w.run("save_report", name="Prices", blocks=[button, TEXT])).startswith("Made")
    [row] = await w.reports.list("u")
    row = await w.reports.get("u", row.id)
    assert row.blocks[0] == {"type": "button", "label": "Send it", "skill_id": skill.id}
    task = await w.reports.press("u", row.id, skill.id)
    assert (task.title, task.request, task.skill_id) == ("Send prices", "Email the prices", skill.id)
    with pytest.raises(ReportConflict):
        await w.reports.press("u", row.id, other.id)
    with pytest.raises(LookupError):
        await w.reports.press("v", row.id, skill.id)
    await w.skills.update("u", skill.id, name="Mail prices")
    assert (await w.reports.with_names(row))[0]["skill"] == "Mail prices"
    await w.skills.delete("u", skill.id)
    assert await w.reports.with_names(row) == [TEXT]
    with pytest.raises(ReportConflict):
        await w.reports.press("u", row.id, skill.id)


@pytest.mark.asyncio
async def test_refresh() -> None:
    w = ReportWorld()
    await w.run("save_report", name="Prices", blocks=[CHART])
    [row] = await w.reports.list("u")
    task = await w.reports.refresh("u", row.id)
    assert "“Prices”" in task.request and "open_report" in task.request and task.title == "Update “Prices”"
    skill = await w.routine("Daily prices")
    await w.run("save_report", ToolContext(user_id="u", reports=w.reports, skill_id=skill.id), name="Prices", blocks=[CHART])
    assert (await w.reports.refresh("u", row.id)).skill_id == skill.id
    await w.reports.comment("u", row.id, "Add Infosys")
    task = await w.reports.refresh("u", row.id)
    assert task.skill_id is None and "Add Infosys" in task.request


@pytest.mark.asyncio
async def test_a_routine_keeps_it_up_to_date_and_tells() -> None:
    w = ReportWorld(LLM(tool("save_report", name="Prices", blocks=[CHART]), AgentTurn(text="Done, prices are up"), tool("save_report", name="Prices", blocks=[TABLE]), AgentTurn(text="Again")))
    skill = await w.routine(steps=["Check"])
    await w.fire(skill)
    [row] = await w.reports.list("u")
    assert row.skill_id == skill.id and row.task_id
    assert w.told[-1][1] == f"Morning check\nDone, prices are up\n\nLive report “Prices”: https://app.example/reports/{row.id}"
    await w.fire(skill)
    again = await w.reports.get("u", row.id)
    assert again.blocks[0]["type"] == "table" and again.version == 2
    assert (await w.tasks.get("u", again.task_id)).sources == ["Your reports"]


@pytest.mark.asyncio
async def test_in_chat() -> None:
    w = ReportWorld(LLM(tool("save_report", name="Prices", blocks=[CHART]), AgentTurn(text="Here it is")))
    bot = await w.bot()
    said = await w.chat.chat("make a price report", None, user_id="u", bot_id=bot)
    [row] = await w.reports.list("u")
    assert said["reports"] == [w.reports.ref(row)] and said["files"] == [] and row.bot_id == bot
    await w.bots.delete("u", bot)
    assert await w.reports.list("u") == []


def test_logs_keep_what_is_in_it_out() -> None:
    args, result = redact("save_report", {"name": "Prices", "blocks": [CHART], "how": "secret"}, "Made it. Secret comment")
    assert "Tata" not in str(args) and "secret" not in str(args) and "Secret" not in result


# ---------- the API ----------


def test_the_api_and_sharing() -> None:
    from jarvis_ai.api.main import app

    with TestClient(app) as client:
        me, reports = {"X-User-ID": "u"}, app.state.reports
        skill = client.post("/api/v1/skills", headers=me, json={"name": "Send", "instructions": "Send it"}).json()
        client.portal.call(lambda: reports.save("u", None, "Prices", [CHART, {"type": "button", "label": "Go", "skill": "Send"}], "private note"))
        [head] = client.get("/api/v1/reports", headers=me).json()
        url = f"/api/v1/reports/{head['id']}"
        assert head["shared"] is False and "blocks" not in head
        assert client.get(url, headers={"X-User-ID": "v"}).status_code == 404 and client.get(url).status_code == 401
        assert client.post(f"{url}/comments", headers=me, json={"text": "  "}).status_code == 422
        note = client.post(f"{url}/comments", headers=me, json={"text": "Private comment", "about": "Price"}).json()
        whole = client.get(url, headers=me).json()
        assert whole["blocks"][1] == {"type": "button", "label": "Go", "skill_id": skill["id"], "skill": "Send"} and whole["comments"] == [note]

        def opened(key):
            return client.post("/api/v1/shared-report", json={"key": key})

        assert opened("x").status_code == opened("").status_code == opened("a" * 43).status_code == 404
        assert client.put(f"{url}/share", headers={"X-User-ID": "v"}, json={"on": True}).status_code == 404
        key = client.put(f"{url}/share", headers=me, json={"on": True}).json()["share_key"]
        assert client.put(f"{url}/share", headers=me, json={"on": True}).json()["share_key"] == key
        seen = opened(key)
        assert set(seen.json()) == {"name", "updated_at", "blocks"} and [b["type"] for b in seen.json()["blocks"]] == ["chart"]
        assert "rivate" not in seen.text and skill["id"] not in seen.text
        assert client.put(f"{url}/share", headers=me, json={"on": False}).json() == {"share_key": None}
        assert opened(key).status_code == 404
        assert client.put(f"{url}/share", headers=me, json={"on": True}).json()["share_key"] != key  # an old link never comes back
        assert opened(key).status_code == 404

        assert client.post(f"{url}/press", headers=me, json={"skill_id": "nope"}).status_code == 409
        assert client.post(f"{url}/press", headers=me, json={"skill_id": skill["id"]}).status_code == 201
        assert client.delete(f"{url}/comments/{note['id']}", headers=me).status_code == 204
        assert client.delete(url, headers=me).status_code == 204 and client.delete(url, headers=me).status_code == 404
