"""Rules (allow, ask, never), skills and routines."""

from datetime import datetime, timedelta, timezone
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient
from test_bots import LLM, PLAN, World, tool

from jarvis_ai.api.main import app
from jarvis_ai.billing.plans import PlanLimitError
from jarvis_ai.llm.agent_types import AgentTurn
from jarvis_ai.policy import rules
from jarvis_ai.skills import InMemorySkillsStore, SkillError, Skills
from jarvis_ai.skills.models import next_run
from jarvis_ai.tasks import TaskConflict
from jarvis_ai.tools.registry import build_default_registry
from tests.conftest import FITS

UTC = timezone.utc


class Notes(list):
    async def notify(self, user_id, kind, message, **options):
        self.append((kind, message.text, options["dedupe_key"]))


class SkillWorld(World):
    def __init__(self, llm: LLM | None = None, *, limits: bool = False, zone: str = "Asia/Kolkata") -> None:
        super().__init__(llm)
        self.told, self.zone = Notes(), zone
        self.skill_store = InMemorySkillsStore()
        self.bots._skills = self.skill_store

        async def settings(_user):
            return SimpleNamespace(timezone=self.zone)

        self.skills = Skills(
            self.skill_store,
            bots=self.bots,
            billing=self.billing,
            user_settings=SimpleNamespace(get=settings),
            notifier=self.told,
        )
        self.skills.tasks = self.tasks
        self.chat._skills = self.tasks._runner._skills = self.skills
        if not limits:
            self.billing._limits_on = False

    async def routine(self, name="Morning check", bot_id=None, **more):
        return await self.skills.create(
            "u", bot_id, name=name, instructions="Check my inbox", days=[0, 1, 2, 3, 4, 5, 6], at_time="08:00", **more
        )

    async def one(self, skill):
        return next(s for s in await self.skill_store.list("u") if s.id == skill.id)

    async def fire(self, skill, late=timedelta(minutes=1)) -> int:
        """Pretend the routine's time has just come."""
        count = await self.skills.fire_due((await self.one(skill)).next_run_at + late)
        await self.dispatch.drain()
        return count


# ---------- rules ----------


@pytest.mark.asyncio
async def test_rules_decide_whether_to_ask() -> None:
    w = SkillWorld(LLM(tool("save_note", content="milk"), tool("save_note", content="milk"), AgentTurn(text="Saved"), plan=FITS))
    bot = await w.bot()
    asked = await w.chat.chat("jot milk down", None, user_id="u", bot_id=bot)
    assert asked["pending_action"]["tool_name"] == "save_note"
    await w.bots.update("u", bot, rules={"save_notes": "allow"})
    done = await w.chat.chat("jot milk down", None, user_id="u", bot_id=bot)
    assert done["pending_action"] is None and done["tools_used"] == ["save_note"]
    # Another bot still asks, and a plain "save note" request follows the same rule.
    assert (await w.chat.chat("save a note: milk", None, user_id="u"))["pending_action"]


@pytest.mark.asyncio
async def test_never_hides_the_tool_and_refuses_it() -> None:
    w = SkillWorld(LLM(tool("save_note", content="x"), AgentTurn(text="I can’t")))
    seen = []
    original = w.llm.agent_turn

    async def spy(messages, tools):
        seen.append({t["function"]["name"] for t in tools})
        return await original(messages, tools)

    w.llm.agent_turn = spy
    bot = await w.bot()
    await w.bots.update("u", bot, rules={"save_notes": "never"})
    said = await w.chat.chat("save a note: x", None, user_id="u", bot_id=bot)
    assert said["pending_action"] is None and said["message"] == "I can’t"
    assert all("save_note" not in names and "get_note" in names for names in seen)


@pytest.mark.asyncio
async def test_ask_first_works_for_things_that_are_normally_free() -> None:
    w = SkillWorld(LLM(tool("web_search", query="x")))
    w.chat._tools = build_default_registry(web=True)
    bot = await w.bot()
    await w.bots.update("u", bot, rules={"web": "ask"})
    assert (await w.chat.chat("look up x", None, user_id="u", bot_id=bot))["pending_action"]["tool_name"] == "web_search"


@pytest.mark.asyncio
async def test_always_allow_button() -> None:
    w = SkillWorld(LLM(tool("save_note", content="a"), tool("save_note", content="b"), AgentTurn(text="Both saved"), plan=FITS))
    asked = await w.chat.chat("jot down a and b", None, user_id="u")
    done = await w.chat.approve_action(asked["pending_action"]["action_id"], "u", always=True)
    assert done["message"] == "Both saved" and done["pending_action"] is None
    [main] = await w.bots.overview("u")
    assert {r["id"]: r["choice"] for r in main["rules"]}["save_notes"] == "allow"


@pytest.mark.asyncio
async def test_some_things_always_ask() -> None:
    w = SkillWorld(LLM(tool("forget_all_memories"), AgentTurn(text="Done"), plan='{"steps": [{"name": "Clean"}]}'))
    bot = await w.bot()
    with pytest.raises(ValueError):
        await w.bots.update("u", bot, rules={"forget_all": "allow"})
    with pytest.raises(ValueError):
        await w.bots.update("u", bot, rules={"nonsense": "allow"})
    await w.memory.add_fact("u", "keep me")
    asked = await w.chat.chat("forget everything", None, user_id="u")
    action = asked["pending_action"]["action_id"]
    assert (await w.chat.approve_action(action, "u", always=True))["status_code"] == 409
    assert len(await w.memory.list("u")) == 1  # nothing ran, and it can still be approved once
    assert (await w.chat.approve_action(action, "u"))["status"] == "executed"
    # Even a rule written straight into the database can't switch the question off.
    assert rules.choice({"forget_all": "allow"}, "forget_all_memories") == "ask"

    w.llm.turns = [tool("forget_all_memories")]
    task = await w.tasks.create("u", "clean up")
    await w.dispatch.drain()
    waiting = (await w.tasks.get("u", task.id)).waiting_step().action_id
    with pytest.raises(TaskConflict):
        await w.tasks.approve_action(waiting, "u", always=True)


@pytest.mark.asyncio
async def test_always_allow_from_a_task() -> None:
    w = SkillWorld(LLM(tool("save_note", content="a"), plan='{"steps": [{"name": "Note it"}]}'))
    bot = await w.bot()
    task = await w.tasks.create("u", "note it", bot_id=bot)
    await w.dispatch.drain()
    step = (await w.tasks.get("u", task.id)).waiting_step()
    await w.tasks.approve_action(step.action_id, "u", always=True)
    assert (await w.bots.resolve("u", bot)).rules["save_notes"] == "allow"
    assert (await w.bots.resolve("u", None)).rules == {}


# ---------- skills ----------


@pytest.mark.asyncio
async def test_saved_steps_skip_planning() -> None:
    w = SkillWorld(LLM(plan=PLAN))
    planned = await w.skills.create("u", None, name="Planned", instructions="Sum up my week")
    saved = await w.skills.create("u", None, name="Saved", instructions="Sum up my week", steps=["Read", "Write"])
    first, second = await w.skills.run("u", planned.id), await w.skills.run("u", saved.id)
    await w.dispatch.drain()
    first, second = await w.tasks.get("u", first.id), await w.tasks.get("u", second.id)
    assert [s.model_tier for s in first.steps] == ["big", "small", "small"]
    assert [s.name for s in second.steps] == ["Read", "Write"]
    assert (first.title, second.title, second.source, second.skill_id) == ("Planned", "Saved", "skill", saved.id)
    assert (await w.one(saved)).runs == 1 and w.told == []  # the user is watching this one


@pytest.mark.asyncio
async def test_skills_belong_to_one_bot() -> None:
    w = SkillWorld(LLM(tool("use_skill", name="weekly SUM"), AgentTurn(text="ok"), tool("use_skill", name="Weekly sum")))
    bot = await w.bot()
    await w.skills.create("u", bot, name="Weekly sum", instructions="Ten lines at most")
    await w.chat.chat("do the weekly sum", None, user_id="u", bot_id=bot)
    assert "- Weekly sum" in w.llm.systems[-1]
    await w.chat.chat("do the weekly sum", None, user_id="u")
    assert "Weekly sum" not in w.llm.systems[-1]
    with pytest.raises(SkillError):
        await w.skills.create("u", bot, name="weekly sum", instructions="again")
    await w.skills.create("u", None, name="weekly sum", instructions="fine for another bot")
    await w.bots.delete("u", bot)
    assert [s.bot_id for s in await w.skills.list("u")] == [None]


@pytest.mark.asyncio
async def test_other_peoples_skills_do_not_exist() -> None:
    w = SkillWorld()
    skill = await w.routine()
    for call in (w.skills.run("x", skill.id), w.skills.update("x", skill.id, paused=True), w.skills.delete("x", skill.id)):
        with pytest.raises(LookupError):
            await call
    with pytest.raises(LookupError):
        await w.skills.create("u", await w.bot(user="x"), name="a", instructions="b")


@pytest.mark.asyncio
async def test_chat_can_set_up_a_routine_after_an_ok() -> None:
    call = tool("save_skill", name="Inbox check", instructions="Check my inbox", days=["mon", "fri"], time="08:00")
    w = SkillWorld(LLM(call, AgentTurn(text="It’s set")))
    asked = await w.chat.chat("check my inbox every monday and friday at 8", None, user_id="u")
    assert await w.skills.list("u") == []
    await w.chat.approve_action(asked["pending_action"]["action_id"], "u")
    [skill] = await w.skills.list("u")
    assert (skill.days, skill.at_time, skill.when()) == ([0, 4], "08:00", "mon, fri at 08:00")
    registry = w.chat.tools
    ctx = w.chat._tool_context("u")
    for bad in ({"days": ["mon"]}, {"time": "08:00"}, {"days": ["mon"], "time": "25:00"}, {"days": ["x"], "time": "08:00"}):
        said = await registry.run("save_skill", {"name": "n", "instructions": "i", **bad}, ctx)
        assert said.startswith("Error")
    assert "Paused" in await registry.run("pause_routine", {"name": "inbox check"}, ctx)
    assert (await w.one(skill)).paused


# ---------- routines ----------


def test_next_run() -> None:
    thursday = datetime(2026, 12, 24, 2, 0, tzinfo=UTC)  # 7:30 am in India
    every = list(range(7))
    assert next_run(every, "08:00", "Asia/Kolkata", thursday) == datetime(2026, 12, 24, 2, 30, tzinfo=UTC)
    assert next_run(every, "07:30", "Asia/Kolkata", thursday) == datetime(2026, 12, 25, 2, 0, tzinfo=UTC)
    assert next_run([0], "08:00", "Asia/Kolkata", thursday) == datetime(2026, 12, 28, 2, 30, tzinfo=UTC)
    # Same clock time on both sides of a daylight saving change.
    before = next_run([5], "08:00", "America/New_York", datetime(2026, 10, 30, tzinfo=UTC))
    after = next_run([6], "08:00", "America/New_York", datetime(2026, 10, 30, tzinfo=UTC))
    assert (before.hour, after.hour) == (12, 13)


@pytest.mark.asyncio
async def test_routine_runs_once_and_reports() -> None:
    w = SkillWorld(LLM(AgentTurn(text="Two emails matter")))
    skill = await w.routine(steps=["Check"])
    due = skill.next_run_at
    assert await w.skills.fire_due(due - timedelta(seconds=1)) == 0
    assert await w.fire(skill) == 1
    assert await w.skills.fire_due(due + timedelta(minutes=2)) == 0
    assert w.told == [("routine", "Morning check\nTwo emails matter", w.told[0][2])]
    after = await w.one(skill)
    assert after.next_run_at == due + timedelta(days=1) and after.runs == 1


@pytest.mark.asyncio
async def test_two_workers_start_it_once() -> None:
    w = SkillWorld()
    skill = await w.routine(steps=["Check"])
    now = skill.next_run_at + timedelta(minutes=1)
    assert await w.skills._fire(skill, now) is True
    assert await w.skills._fire(skill, now) is False


@pytest.mark.asyncio
async def test_routine_waiting_for_an_ok_does_not_pile_up() -> None:
    w = SkillWorld(LLM(tool("save_note", content="x")))
    skill = await w.routine(steps=["Check"])
    await w.fire(skill)
    assert "I need your OK to save note" in w.told[-1][1]
    assert await w.fire(skill) == 0
    assert "still waiting" in (await w.one(skill)).last_error
    assert len(await w.tasks.list("u")) == 1


@pytest.mark.asyncio
async def test_routine_pauses_after_three_failures() -> None:
    w = SkillWorld()

    async def broken(messages, tools):
        raise RuntimeError("model is down")

    w.llm.agent_turn = broken
    skill = await w.routine(steps=["Check"])
    for _ in range(3):
        assert await w.fire(skill) == 1
    stopped = await w.one(skill)
    assert stopped.paused and stopped.next_run_at is None and "paused it" in w.told[-1][1] and len(w.told) == 3
    again = await w.skills.update("u", skill.id, paused=False)
    assert again.next_run_at and again.failures == 0 and again.last_error is None


@pytest.mark.asyncio
async def test_routine_skips() -> None:
    w = SkillWorld()
    bot = await w.bot(limit=10)
    skill = await w.routine(bot_id=bot, steps=["Check"])
    await w.bots.update("u", bot, paused=True)
    assert await w.fire(skill) == 0 and w.told == []  # the user paused it, so no message
    await w.bots.update("u", bot, paused=False)
    w.spend(bot, "1")
    assert await w.fire(skill) == 0 and "limit of ₹10" in w.told[-1][1]
    w.spend(bot, "0")
    assert await w.fire(skill, late=timedelta(hours=7)) == 0
    assert "offline" in (await w.one(skill)).last_error
    # The user moved: the old time no longer counts, and the next one is right.
    w.zone = "Europe/London"
    old = (await w.one(skill)).next_run_at
    assert await w.fire(skill) == 0
    assert next_run(list(range(7)), "08:00", "Europe/London", old) == (await w.one(skill)).next_run_at
    w.zone = "Asia/Kolkata"
    [listed] = await w.skills.list("u")
    assert listed.next_run_at.astimezone(timezone(timedelta(hours=5, minutes=30))).hour == 8


@pytest.mark.asyncio
async def test_plan_caps() -> None:
    w = SkillWorld(limits=True)
    first, _second = await w.routine("one", steps=["a"]), await w.routine("two", steps=["a"])
    with pytest.raises(PlanLimitError, match="up to 2 routines"):
        await w.routine("three")
    third = await w.skills.create("u", None, name="three", instructions="only when asked")
    with pytest.raises(PlanLimitError):
        await w.skills.update("u", third.id, days=[1], at_time="09:00")
    await w.skills.update("u", first.id, paused=True)
    third = await w.skills.update("u", third.id, days=[1], at_time="09:00")
    with pytest.raises(PlanLimitError):
        await w.skills.update("u", first.id, paused=False)
    assert (await w.skills.update("u", third.id, name="3", at_time="10:00")).at_time == "10:00"  # editing is fine
    # Runs count as background tasks: two a day on Free.
    await w.skills.run("u", first.id)
    await w.skills.run("u", first.id)
    with pytest.raises(PlanLimitError):
        await w.skills.run("u", first.id)


def test_routes() -> None:
    base, me, other = "/api/v1/skills", {"X-User-ID": "skill-user"}, {"X-User-ID": "skill-other"}
    with TestClient(app) as client:
        assert client.get(base).status_code == 401
        good = {"name": "Bills", "instructions": "List bills due", "schedule": {"days": [0], "time": "09:00"}}
        made = client.post(base, json=good, headers=me)
        assert made.status_code == 201 and made.json()["next_run_at"]
        assert client.post(base, json=good, headers=me).status_code == 409  # same name
        for bad in ({"name": ""}, {"instructions": " "}, {"schedule": {"days": [7], "time": "09:00"}},
                    {"schedule": {"days": [], "time": "09:00"}}, {"schedule": {"days": [1], "time": "9am"}}):
            assert client.post(base, json={**good, **bad}, headers=me).status_code == 422
        url = f"{base}/{made.json()['id']}"
        assert client.patch(url, json={"paused": True}, headers=me).json()["paused"] is True
        cleared = client.patch(url, json={"schedule": None}, headers=me).json()
        assert cleared["schedule"] is None and cleared["name"] == "Bills" and cleared["paused"] is False
        assert client.patch(url, json={"paused": True}, headers=other).status_code == 404
        ran = client.post(f"{url}/run", headers=me)
        assert ran.status_code == 201 and ran.json()["skill_id"] == made.json()["id"]
        assert client.post(f"{url}/run", headers=me).status_code == 201
        assert client.post(f"{url}/run", headers=me).status_code == 402  # two tasks a day on Free
        assert client.delete(url, headers=me).status_code == 204 and client.get(base, headers=me).json() == []

        [main] = client.get("/api/v1/bots", headers=me).json()
        bot = f"/api/v1/bots/{main['id']}"
        assert client.patch(bot, json={"rules": {"send_email": "never"}}, headers=me).status_code == 200
        assert client.patch(bot, json={"rules": {"save_skills": "allow"}}, headers=me).status_code == 422
        choices = {r["id"]: r["choice"] for r in client.get("/api/v1/bots", headers=me).json()[0]["rules"]}
        assert (choices["send_email"], choices["save_skills"], choices["read_email"]) == ("never", "ask", "allow")


def test_days_off_are_skipped() -> None:
    every, friday = list(range(5)), datetime(2026, 12, 25, 1, 0, tzinfo=UTC)
    skip = ["2026-12-25 Christmas", "2026-12-28"]
    assert next_run(every, "08:00", "Asia/Kolkata", friday, skip) == datetime(2026, 12, 29, 2, 30, tzinfo=UTC)
    weeks = [f"2027-01-{d:02}" for d in range(1, 32)]
    assert next_run([4], "08:00", "UTC", datetime(2026, 12, 31, tzinfo=UTC), weeks) == datetime(2027, 2, 5, 8, tzinfo=UTC)


@pytest.mark.asyncio
async def test_a_routine_does_not_run_on_its_days_off() -> None:
    w = SkillWorld()
    skill = await w.skills.create("u", None, name="Brief", instructions="x", days=list(range(7)), at_time="08:00")
    first, second = skill.next_run_at, skill.next_run_at + timedelta(days=1)
    changed = await w.skills.update("u", skill.id, skip=[f"{first.date()} Holiday", f"{first.date()} Same day"])
    assert changed.next_run_at == second and changed.skip == [f"{first.date()} Same day"]
    assert await w.skills.fire_due(first + timedelta(minutes=1)) == 0
    assert await w.skills.fire_due(second + timedelta(minutes=1)) == 1
    assert any("have all passed" in text for _, text, _ in w.told) == (second.date() > first.date())
    assert (await w.skills.update("u", skill.id, name="Renamed")).skip == changed.skip
    assert (await w.skills.update("u", skill.id, days=None, at_time=None)).skip == []
    with pytest.raises(SkillError):
        await w.skills.update("u", skill.id, days=[0], at_time="08:00", skip=["2027-02-31"])


@pytest.mark.asyncio
async def test_holidays_come_only_from_what_the_page_says() -> None:
    from datetime import date
    from types import SimpleNamespace as NS

    from jarvis_ai.skills.days_off import find_days_off

    class Web:
        async def search(self, user_id, query):
            assert "2027" in query
            return [NS(url="https://a.example"), NS(url="https://b.example")]

        async def read(self, user_id, url):
            return "Holidays 2027", "Closed" if url.endswith("a.example") else "26 January Republic Day, 26 March 2027 Good Friday"

    class Model:
        async def complete(self, message, system=None):
            return '{"days": [{"date": "2027-03-26", "name": "Good Friday"}, {"date": "2027-01-26", "name": "Republic Day"}, {"date": "2027-08-15", "name": "Invented"}, "x"]}'

    found = await find_days_off(Web(), Model(), "u", "NSE", date(2026, 12, 26))
    assert found == {"days": ["2027-01-26 Republic Day", "2027-03-26 Good Friday"], "url": "https://b.example"}


def test_looking_up_holidays_over_http() -> None:
    from fastapi import FastAPI
    from fastapi.testclient import TestClient

    from jarvis_ai.skills.routes import router
    from jarvis_ai.web.search import WebError

    class Web:
        broken = False

        async def search(self, user_id, query):
            if self.broken:
                raise WebError("Search is down.")
            return [SimpleNamespace(url="https://a.example")]

        async def read(self, user_id, url):
            return "Holidays", "Far off"

    class Model:
        async def complete(self, message, system=None):
            return '{"days": []}'

    async def settings(_user):
        return SimpleNamespace(timezone="Asia/Kolkata")

    w, app = SkillWorld(limits=True), FastAPI()
    app.include_router(router)
    state = app.state
    state.web, state.bots, state.billing, state.skills = Web(), w.bots, w.billing, w.skills
    state.user_settings, state.model_keys = SimpleNamespace(get=settings), None
    state.orchestrator = SimpleNamespace(llm=Model())
    with TestClient(app) as client:
        ask = lambda about="NSE": client.post("/api/v1/skills/days-off", json={"about": about}, headers={"X-User-ID": "u"})
        assert ask("x").status_code == 422
        Web.broken = True
        for _ in range(5):  # a failed search isn't counted
            assert ask().status_code == 502
        Web.broken = False
        assert [ask().status_code for _ in range(4)] == [200, 200, 200, 402]  # three searches a day on Free
        state.web = None
        assert ask().status_code == 409


@pytest.mark.asyncio
async def test_a_skill_cannot_save_another_skill() -> None:
    w = SkillWorld(LLM(AgentTurn(text="Done"), AgentTurn(text="Done")))
    skill = await w.skills.create("u", None, name="Facts", instructions="Write five facts")
    for task, hidden in ((await w.skills.run("u", skill.id), True), (await w.tasks.create("u", "Write five facts"), False)):
        ctx = await w.tasks._runner._tool_context(task, await w.bots.resolve("u", None))
        assert ("save_skill" in ctx.hidden, "save_note" in ctx.hidden) == (hidden, hidden)
    noted = await w.skills.create("u", None, name="Noted", instructions="Write a fact and save it as a note")
    ctx = await w.tasks._runner._tool_context(await w.skills.run("u", noted.id), await w.bots.resolve("u", None))
    assert "save_note" not in ctx.hidden
