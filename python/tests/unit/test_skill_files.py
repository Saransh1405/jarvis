"""Skills that every bot can use, and files that belong to a skill."""

import os
from datetime import datetime, timezone
from uuid import uuid4

import pytest
import pytest_asyncio
from fastapi.testclient import TestClient
from test_bots import LLM, tool
from test_files import picture
from test_skills import SkillWorld

from jarvis_ai.api.main import app
from jarvis_ai.billing import build_billing
from jarvis_ai.config.settings import Settings
from jarvis_ai.files import Files, InMemoryFiles
from jarvis_ai.files import store as file_store
from jarvis_ai.files.storage import LocalStorage
from jarvis_ai.files.store import FilesRepository
from jarvis_ai.llm.agent_types import AgentTurn
from jarvis_ai.llm.files import with_files
from jarvis_ai.observability.tool_log import redact
from jarvis_ai.reports import Reports
from jarvis_ai.reports.store import InMemoryReports
from jarvis_ai.skills import InMemorySkillsStore, SkillError, SkillsRepository
from jarvis_ai.tasks.goal import GoalRun, new_goal
from jarvis_ai.tasks.models import Task
from jarvis_ai.tasks.runner import NOT_GIVEN

PRICES = b"Item,Rate\nOak chair,4200\nPine desk,9100\n"


class Reader(LLM):
    """Remembers what each user message said, with its files opened."""

    def __init__(self, *turns, plan="") -> None:
        super().__init__(*turns, plan=plan)
        self.read, self.prompts = [], []

    async def agent_turn(self, messages, tools):
        opened = [with_files(m) for m in messages if m["role"] == "user"]
        self.read.append("\n".join(text for _, text in opened) + "".join(f"<{f.name}>" for sent, _ in opened for f in sent))
        self.read[-1] += "\n".join(str(m["content"]) for m in messages if m["role"] == "tool")
        return await super().agent_turn(messages, tools)

    async def complete(self, prompt, *, system=None):
        self.prompts.append(prompt)
        return await super().complete(prompt, system=system)


class FilesWorld(SkillWorld):
    def __init__(self, tmp_path, *turns, plan="") -> None:
        super().__init__(Reader(*turns, plan=plan))
        self.files = Files(InMemoryFiles(), LocalStorage(str(tmp_path), "http://here"), build_billing(Settings()))
        self.files.skills = self.skills
        self.skills._files = self.bots._files = self.chat._files = self.tasks._runner._files = self.files

    async def upload(self, name="prices.csv", data=PRICES, user="u") -> str:
        return (await self.files.save(user, name, data, "upload")).id

    async def skill(self, name="Quote", bot=None, **more):
        return await self.skills.create("u", bot, name=name, instructions="Write a quote from the price list", **more)


# ---------- the records ----------


@pytest_asyncio.fixture(params=["memory", "postgres"])
async def stores(request):
    if request.param == "memory":
        yield InMemorySkillsStore(), InMemoryFiles()
        return
    if not (url := os.environ.get("JARVIS_TEST_DATABASE_URL")):
        pytest.skip("needs JARVIS_TEST_DATABASE_URL")
    from jarvis_ai.db import create_pool, run_migrations

    pool = await create_pool(url)
    await run_migrations(pool)
    await run_migrations(pool)
    yield SkillsRepository(pool), FilesRepository(pool)
    await pool.close()


@pytest.mark.asyncio
async def test_what_is_kept(stores) -> None:
    skills, _ = stores
    user, ref = str(uuid4()), {"id": "f1", "name": "a “b”.csv", "mime": "text/csv", "pages": 1}
    plain = await skills.create(user, None, name="Plain", instructions="x")
    assert (plain.shared, plain.files) == (False, [])
    made = await skills.create(user, "bot", name="Quote", instructions="x", shared=True, files=[ref])
    assert (made.shared, made.files) == (True, [ref]) and (await skills.get(user, made.id)).files == [ref]
    await skills.update(made.id, files=[], shared=False)
    now = await skills.get(user, made.id)
    assert (now.shared, now.files) == (False, [])


@pytest.mark.asyncio
async def test_a_shared_skill_outlives_its_bot(stores) -> None:
    skills, _ = stores
    user, soon = str(uuid4()), datetime.now(timezone.utc)
    await skills.create(user, None, name="quote", instructions="the main bot’s own")
    routine = {"days": [0], "at_time": "09:00", "next_run_at": soon, "skip": ["2027-01-26"], "last_task_id": "t", "failures": 2}
    same = await skills.create(user, "bot", name="Quote", instructions="x", shared=True, **routine)
    mail = await skills.create(
        user, "bot", name="Mail", instructions="y", shared=True, files=[{"id": "f"}], paused=True, hook_hash=str(uuid4()),
        trigger={"kind": "webhook"}, trigger_state={"now": "1"}, trigger_check_at=soon, trigger_from=soon,
    )
    own = await skills.create(user, "bot", name="Own", instructions="z")
    other = await skills.create(user, "bot 2", name="Other", instructions="z", shared=True, days=[1], at_time="10:00")
    await skills.delete_for_bot("someone else", "bot")
    await skills.delete_for_bot(user, "bot")
    left = {s.id: s for s in await skills.list(user)}
    assert own.id not in left and (left[other.id].bot_id, left[other.id].days) == ("bot 2", [1])
    for skill, name in ((same, "Quote (shared)"), (mail, "Mail")):
        now = left[skill.id]
        assert (now.bot_id, now.name, now.shared, now.instructions) == (None, name, True, skill.instructions)
        # It would run with the main bot's permissions, which nobody agreed to.
        assert not now.is_routine and not now.paused and not now.has_address and now.trigger_now is None
        assert (now.next_run_at, now.trigger_check_at, now.last_task_id, now.failures, now.skip) == (None, None, None, 0, [])
    assert left[mail.id].files == [{"id": "f"}]


@pytest.mark.asyncio
async def test_a_file_in_a_skill_is_not_cleaned_up(stores, monkeypatch) -> None:
    _, files = stores
    user = str(uuid4())
    kept, unsent, stays, goes = [await files.add(user, n, "text/csv", 5, "upload", None) for n in "abcd"]
    for row in (kept, unsent, stays, goes):
        await files.ready(row.id, "text/csv", 1)
    await files.keep("someone else", [unsent.id])
    await files.keep(user, [kept.id])
    await files.attach(user, [stays.id, goes.id], "chat", "bot")
    monkeypatch.setattr(file_store, "UPLOAD_TIME", file_store.timedelta(0))
    monkeypatch.setattr(file_store, "UNUSED_TIME", file_store.timedelta(0))
    found = await files.leftovers()
    assert unsent.id in found and kept.id not in found
    await files.hide_for_bot(user, "bot", {stays.id})
    left = {f.id: f for f in await files.list(user)}
    assert set(left) == {kept.id, stays.id} and left[stays.id].bot_id is None


# ---------- skills for every bot ----------


@pytest.mark.asyncio
async def test_every_bot_can_use_a_shared_skill() -> None:
    w = SkillWorld(LLM(tool("use_skill", name="quote"), AgentTurn(text="Done")))
    sales, launch = await w.bot("Sales"), await w.bot("Launch")
    shared = await w.skills.create("u", sales, name="Quote", instructions="Write it in rupees", shared=True, days=[0], at_time="09:00")
    await w.skills.create("u", sales, name="Private", instructions="x")
    assert (await w.chat.chat("make a quote", None, user_id="u", bot_id=launch))["message"] == "Done"
    assert "- Quote" in w.llm.systems[0] and "Private" not in w.llm.systems[0]
    assert "runs mon" not in w.llm.systems[0] and "runs mon" in await w.skills.prompt("u", sales)  # another bot's routine
    assert await w.skills.find("u", launch, "Quote") is None  # it can't pause or change it
    assert (await w.skills.find_usable("u", None, "quote")).id == shared.id
    # Its own skill counts more than a shared one of the same name.
    own = await w.skills.create("u", launch, name="Quote", instructions="Mine")
    assert (await w.skills.find_usable("u", launch, "Quote")).id == own.id
    assert (await w.skills.prompt("u", launch)).count("- Quote") == 1
    with pytest.raises(SkillError, match="Every bot can already use"):
        await w.skills.update("u", own.id, shared=True)
    assert await w.skills.usable("someone else", None) == []


@pytest.mark.asyncio
async def test_a_shared_skill_follows_the_rules_of_the_bot_that_runs_it() -> None:
    w = SkillWorld()
    sales, launch = await w.bot("Sales"), await w.bot("Launch")
    skill = await w.skills.create("u", sales, name="Quote", instructions="x", steps=["Write it"], shared=True)
    task = await w.skills.run("u", skill.id, scope=launch)
    await w.dispatch.drain()
    assert task.bot_id == launch and set(w.llm.billed) == {launch}
    assert (await w.one(skill)).last_task_id is None  # the last run is what its own bot did
    assert (await w.skills.run("u", skill.id)).bot_id == sales
    await w.skills.update("u", skill.id, shared=False)
    with pytest.raises(LookupError):
        await w.skills.run("u", skill.id, scope=launch)
    await w.dispatch.drain()


@pytest.mark.asyncio
async def test_a_report_button_with_a_shared_skill() -> None:
    w = SkillWorld()
    sales, launch = await w.bot("Sales"), await w.bot("Launch")
    skill = await w.skills.create("u", sales, name="Quote", instructions="x", steps=["Write it"], shared=True)
    reports = Reports(InMemoryReports())
    reports.skills = w.skills
    report, _ = await reports.save("u", launch, "Orders", [{"type": "text", "text": "Hi"}, {"type": "button", "label": "New quote", "skill": "Quote"}])
    assert (await reports.press("u", report.id, skill.id)).bot_id == launch
    await w.dispatch.drain()
    await w.skills.update("u", skill.id, shared=False)
    assert all(b["type"] != "button" for b in await reports.with_names(await reports.get("u", report.id)))


# ---------- files in skills ----------


@pytest.mark.asyncio
async def test_files_of_a_skill(tmp_path) -> None:
    w = FilesWorld(tmp_path)
    prices, theirs = await w.upload(), await w.upload(user="someone else")
    skill = await w.skill(files=[prices, prices])
    assert [(f["id"], f["name"]) for f in skill.files] == [(prices, "prices.csv")]
    with pytest.raises(LookupError):
        await w.skills.update("u", skill.id, files=[prices, theirs])
    with pytest.raises(SkillError, match="up to 5"):
        await w.skills.update("u", skill.id, files=[str(n) for n in range(6)])
    await w.files.delete("u", prices)
    [listed] = await w.skills.list("u")
    assert listed.files[0]["missing"] is True
    more = await w.upload("terms.csv")
    changed = await w.skills.update("u", skill.id, files=[prices, more])  # the deleted one doesn't stop the user from saving
    assert [f["name"] for f in changed.files] == ["prices.csv", "terms.csv"] and "missing" not in changed.files[0]
    assert (await w.skills.update("u", skill.id, name="Offer")).files == changed.files
    assert (await w.skills.update("u", skill.id, files=[])).files == []


@pytest.mark.asyncio
async def test_a_run_reads_the_files(tmp_path) -> None:
    w = FilesWorld(tmp_path, AgentTurn(text="Two chairs: 8400"), plan='{"title": "Quote", "steps": [{"name": "Write it"}]}')
    skill = await w.skill(files=[await w.upload(), await w.upload("logo.png", picture())])
    task = await w.skills.run("u", skill.id)
    await w.dispatch.drain()
    assert (await w.tasks.get("u", task.id)).status == "done"
    assert "“prices.csv”, “logo.png”" in w.llm.prompts[0] and "4200" not in w.llm.prompts[0]  # the planner only knows their names
    assert "Oak chair" in w.llm.read[0] and "4200" in w.llm.read[0] and "<logo.png>" in w.llm.read[0]


@pytest.mark.asyncio
async def test_the_files_are_there_after_a_yes(tmp_path) -> None:
    w = FilesWorld(tmp_path, tool("save_note", content="x"), AgentTurn(text="Done"))
    skill = await w.skill(files=[await w.upload()], steps=["Write it down as a note"])
    task = await w.skills.run("u", skill.id)
    await w.dispatch.drain()
    waiting = (await w.tasks.get("u", task.id)).waiting_step()
    await w.tasks.approve_action(waiting.action_id, "u")
    await w.dispatch.drain()
    assert (await w.tasks.get("u", task.id)).status == "done" and "4200" in w.llm.read[-1]


@pytest.mark.asyncio
async def test_another_bot_uses_the_files_of_a_shared_skill(tmp_path) -> None:
    w = FilesWorld(tmp_path, tool("use_skill", name="Quote"), AgentTurn(text="8400"))
    sales, launch = await w.bot("Sales"), await w.bot("Launch")
    prices, gone = await w.upload(), await w.upload("old.csv")
    await w.files.attach("u", await w.files.pick("u", [prices]), "chat", sales)
    skill = await w.skill(bot=sales, shared=True, files=[prices, gone])
    await w.files.delete("u", gone)
    await w.chat.chat("quote two chairs", None, user_id="u", bot_id=launch)
    assert "(comes with “prices.csv”, “old.csv”)" in w.llm.systems[0]
    assert "4200" in w.llm.read[-1] and "“old.csv” was deleted" in w.llm.read[-1]
    # It can look in them and send them too, but only while the skill is shared.
    assert (await w.files.add_up("u", launch, "prices.csv", {"column": "Rate", "by": "", "where": "", "equals": ""}))["rows"] == 2
    [row] = await w.files.to_send("u", launch, ["prices.csv"], conversation_id=None, task_id=None)
    assert row.id == prices
    await w.skills.update("u", skill.id, shared=False)
    with pytest.raises(LookupError):
        await w.files.to_send("u", launch, ["prices.csv"], conversation_id=None, task_id=None)
    # The bot whose chat it came from goes. The skill stays, so its file does too.
    await w.skills.update("u", skill.id, shared=True)
    await w.bots.delete("u", sales)
    [left] = await w.skills.list("u")
    assert left.bot_id is None and "missing" not in left.files[0] and (await w.files.get("u", prices)).bot_id is None


@pytest.mark.asyncio
async def test_chat_saves_a_skill_with_a_file(tmp_path) -> None:
    ask = tool("save_skill", name="Quote", instructions="Write a quote", files=["prices.csv"], for_all_bots=True)
    w = FilesWorld(tmp_path, tool("save_skill", name="Quote", instructions="x", files=["nope.csv"]), ask, AgentTurn(text="Saved"))
    prices = await w.upload()
    said = await w.chat.chat("save this as a skill for all my bots, with the price list", None, user_id="u")
    assert "there is no file called “nope.csv”" in w.llm.read[1]
    shown = said["pending_action"]["arguments"]
    assert shown["files"] == [{"id": prices, "name": "prices.csv"}] and shown["for_all_bots"] is True
    assert await w.skills.list("u") == []
    done = await w.chat.approve_action(said["pending_action"]["action_id"], "u")
    [skill] = await w.skills.list("u")
    assert skill.shared and skill.files[0]["id"] == prices, done


def test_an_open_ended_task_keeps_the_files_in_view() -> None:
    now = datetime.now(timezone.utc)
    task = Task("t", "u", "T", "Compare prices", "running", now, now, goal=new_goal(["x"], 10) | {"files": "“prices.csv”: Oak chair 4200"})
    run = GoalRun.__new__(GoalRun)
    run._rate = 88
    assert "Oak chair" in run._state(task) and "Oak chair" in run._check_prompt(task, "draft", "now") and "Oak chair" in run._sources(task)


def test_what_the_files_say_stays_out_of_the_logs() -> None:
    _, said = redact("use_skill", {"name": "Quote"}, "Follow these: Oak chair 4200")
    assert "4200" not in said


def test_over_http(tmp_path) -> None:
    who = {"X-User-ID": f"skill-files-{uuid4()}"}
    with TestClient(app) as client:
        state = client.app.state
        before = state.skills._files
        state.skills._files = Files(InMemoryFiles(), LocalStorage(str(tmp_path), "http://here"), build_billing(Settings()))
        try:
            prices = client.portal.call(state.skills._files.save, who["X-User-ID"], "prices.csv", PRICES, "upload").id
            body = {"name": "Quote", "instructions": "x", "shared": True, "files": [prices]}
            made = client.post("/api/v1/skills", json=body, headers=who).json()
            assert made["shared"] is True and made["files"] == [{"id": prices, "name": "prices.csv", "mime": "text/csv", "pages": 1, "missing": False}]
            url = f"/api/v1/skills/{made['id']}"
            assert client.patch(url, json={"name": "Offer"}, headers=who).json()["files"] == made["files"]  # only what is sent changes
            assert client.patch(url, json={"files": ["nope"]}, headers=who).status_code == 404
            changed = client.patch(url, json={"files": [], "shared": False}, headers=who).json()
            assert (changed["files"], changed["shared"]) == ([], False)
        finally:
            state.skills._files = before


@pytest.mark.asyncio
async def test_a_run_is_told_not_to_make_up_what_the_user_left_out(tmp_path) -> None:
    w = FilesWorld(tmp_path, AgentTurn(text="You didn’t say which items."), plan='{"title": "Quote", "steps": [{"name": "Write it"}]}')
    skill = await w.skill(files=[await w.upload()])
    await w.skills.run("u", skill.id)
    await w.dispatch.drain()
    assert w.llm.read[0].rstrip().endswith(NOT_GIVEN.strip())  # last, where small models still follow it
