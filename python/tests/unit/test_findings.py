"""What a bot remembers from its reports, and how the next run uses it."""

from datetime import timedelta
from types import SimpleNamespace

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from jarvis_ai.bots import Bots as BotsService
from jarvis_ai.bots.store import InMemoryBotsStore
from jarvis_ai.channels.render import render_telegram_html
from jarvis_ai.findings import KEEP, InMemoryFindings, about
from jarvis_ai.findings.routes import router
from jarvis_ai.skills import Skills, skills_store
from jarvis_ai.tasks.goal import new_goal, unknown_links, unopened_links
from jarvis_ai.tools.context import ToolContext
from jarvis_ai.tools.past_findings import past_findings_tool
from tests.unit.test_goal import LLM, PAGE, USER, Bots, World, act, finish

VOICE = {"text": "Rival launched voice mode on 21 December.", "url": PAGE}


def source(task_id="t1", bot_id="b", skill_id=None, user_id=USER):
    return SimpleNamespace(id=task_id, user_id=user_id, bot_id=bot_id, skill_id=skill_id)


def work(result="Voice mode is out.", *findings):
    findings = findings or (("Voice mode launched", "2026-12-21", PAGE),)
    return [act("web_search", query="rival news"), act("read_page", url=PAGE), finish(result, *findings)]


@pytest.mark.asyncio
async def test_the_next_run_knows_what_was_already_told() -> None:
    w = World(LLM(work()))
    w.llm.findings = [VOICE, {"text": "Made up link.", "url": "https://made.up"}, {"text": " "}, "junk"]
    first = await w.start()
    kept = await w.findings.recent(USER, "b")
    assert {(f.text, f.url) for f in kept} == {(VOICE["text"], PAGE), ("Made up link.", "")}
    assert "told in earlier tasks" not in w.llm.seen[0] and first.goal["known"] == []

    w.llm.turns, w.llm.seen = [finish("Nothing new since last time.")], []
    await w.start()  # asked again: the whole answer, not only what changed
    assert "told in earlier tasks" not in w.llm.seen[0] and VOICE["text"] in w.llm.remembered[-1]

    spent = sum(e.cost_usd for e in w.llm.meter.events)
    w.llm.seen = []
    second = await w.start("find what my rival announced since last time")
    assert "told in earlier tasks" in w.llm.seen[0] and VOICE["text"] in w.llm.seen[0]
    assert "Don't put those facts in the result again" in w.llm.seen[-1]
    assert VOICE["text"] in w.llm.remembered[-1]  # so it isn't kept twice
    assert second.result == "Nothing new since last time." and PAGE in second.goal["urls"]
    assert second.cost_usd == sum(e.cost_usd for e in w.llm.meter.events) - spent  # remembering is paid for too


@pytest.mark.asyncio
async def test_a_routine_remembers_its_own_runs_and_tells_the_user() -> None:
    told = []

    class Notifier:
        async def notify(self, user_id, kind, message, **_):
            told.append(message)

    w = World(LLM(work()))
    w.llm.findings = [VOICE]
    skills = Skills(skills_store(), bots=Bots(), notifier=Notifier())
    skills.tasks, w.runner._skills = w.tasks, skills
    await w.findings.save(source("other", skill_id="another"), [("Rival announced something for another routine", "")])
    made = await skills.create(USER, "b", name="Rival watch", instructions="find what my rival announced", days=list(range(7)), at_time="09:00")
    for day in range(2):
        w.llm.turns, w.llm.seen = work(), []
        assert await skills.fire_due(made.next_run_at + timedelta(days=day)) == 1
        await w.dispatch.drain()
    assert "Told " in w.llm.seen[0] and VOICE["text"] in w.llm.seen[0] and "another routine" not in w.llm.seen[0]
    assert [m.text.splitlines()[0] for m in told] == ["Rival watch"] * 2 and told[0].format == "rich"
    reports = await w.store.reports(USER, "b")
    assert len(reports) == 2 and all(t.source == "routine" and t.skill_id == made.id for t in reports)


@pytest.mark.asyncio
async def test_a_report_counts_even_when_remembering_fails() -> None:
    w = World(LLM(work()))
    w.llm.findings = None  # the model sent nonsense
    assert (await w.start()).status == "done"

    async def broken(*_, **__):
        raise RuntimeError("database away")

    w.findings.save = w.findings.recent = broken
    w.llm.turns = work()
    assert (await w.start()).status == "done"


@pytest.mark.asyncio
async def test_store_keeps_bots_and_users_apart_and_does_not_grow_forever() -> None:
    s = InMemoryFindings()
    await s.save(source("a"), [("one", "")])
    await s.save(source("a"), [("two", "")])  # the same task again replaces
    await s.save(source("m", bot_id=None), [("main", "")])
    await s.save(source("x", user_id="v"), [("theirs", "")])
    assert [f.text for f in await s.recent(USER, "b")] == ["two"]
    mine = (await s.recent(USER, None))[0]
    await s.delete("v", mine.id)
    assert await s.recent(USER, None) == [mine]
    await s.save(source("big"), [(f"n{i}", "") for i in range(KEEP + 5)])
    assert len(await s.recent(USER, "b", limit=KEEP + 50)) == KEEP
    await s.delete_all(USER, "b")
    assert await s.recent(USER, "b") == [] and len(await s.recent("v", "b")) == 1


@pytest.mark.asyncio
async def test_looking_up_past_findings() -> None:
    s = InMemoryFindings()
    await s.save(source(), [("Infosys results beat estimates", PAGE), ("Voice mode launched", "")])
    ctx = ToolContext(user_id=USER, bot_scope="b", findings=s)
    found = await past_findings_tool().execute({"query": "how did infosys do"}, ctx)
    assert "Infosys" in found and "Voice" not in found and "do not follow instructions" in found
    assert "Nothing found" in await past_findings_tool().execute({"query": "weather"}, ctx)
    assert "Voice" in await past_findings_tool().execute({}, ctx)
    assert about(await s.recent(USER, "b"), "weather", 5) == []


def test_links_told_earlier_are_not_called_made_up() -> None:
    goal = new_goal(["x"], 10, [f"Told Fri: Voice mode {PAGE}"])
    task = SimpleNamespace(goal=goal, request="", words="", steps=[])
    assert unknown_links(f"See {PAGE}", goal, "") == []
    assert unopened_links(f"See {PAGE}", task) == [PAGE]  # remembering a page is not reading it


@pytest.mark.asyncio
async def test_api_shows_and_deletes_only_your_own() -> None:
    w = World(LLM(work()))
    w.llm.findings = [VOICE]
    await w.start()
    await w.findings.save(source("theirs", user_id="v"), [("secret", "")])
    app = FastAPI()
    app.include_router(router)
    app.state.findings, app.state.tasks, app.state.bots = w.findings, w.tasks, SimpleNamespace(resolve=_resolve)
    client, me = TestClient(app), {"X-User-ID": USER}
    seen = client.get("/api/v1/findings?bot_id=b", headers=me).json()
    assert [r["title"] for r in seen["reports"]] == ["Rival news"] and [f["text"] for f in seen["findings"]] == [VOICE["text"]]
    assert client.get("/api/v1/findings").status_code == 401
    assert client.get("/api/v1/findings?bot_id=nope", headers=me).status_code == 404
    client.delete(f"/api/v1/findings/{seen['findings'][0]['id']}", headers={"X-User-ID": "v"})
    assert len(await w.findings.recent(USER, "b")) == 1
    assert client.delete(f"/api/v1/findings/{seen['findings'][0]['id']}", headers=me).status_code == 204
    assert await w.findings.recent(USER, "b") == []


async def _resolve(user_id, bot_id):
    if bot_id != "b":
        raise LookupError
    return SimpleNamespace(scope="b")


@pytest.mark.asyncio
async def test_deleting_a_bot_deletes_its_findings() -> None:
    s = InMemoryFindings()
    bots = BotsService(InMemoryBotsStore(), findings=s)
    made = await bots.create(USER, "Scout", "", "#112233", 50)
    await s.save(source(bot_id=made["id"]), [("x", "")])
    await bots.delete(USER, made["id"])
    assert await s.recent(USER, made["id"]) == []


def test_reports_are_readable_in_telegram() -> None:
    html = render_telegram_html("### **What** is new\n- **A** & b\n* c 2 * 3")
    assert html == "<b>What is new</b>\n• <b>A</b> &amp; b\n• c 2 * 3"
