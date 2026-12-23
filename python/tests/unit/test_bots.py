"""Bots: separate chats, memory, tasks and spending."""

from datetime import datetime, timezone
from decimal import Decimal

import pytest
from fastapi.testclient import TestClient

from jarvis_ai.actions.memory import InMemoryPendingActionsStore
from jarvis_ai.api.main import app
from jarvis_ai.billing.service import Billing
from jarvis_ai.billing.store import InMemoryBillingStore
from jarvis_ai.bots import BotUnavailable, Bots
from jarvis_ai.bots.store import InMemoryBotsStore
from jarvis_ai.conversations.memory import InMemoryConversationsStore
from jarvis_ai.jobs.memory import InMemoryJobQueue
from jarvis_ai.jobs.memory_extract import MemoryExtractHandler
from jarvis_ai.llm.agent_types import AgentTurn, ToolCall
from jarvis_ai.llm.stub import StubLLMProvider
from jarvis_ai.llm.usage import current_scope
from jarvis_ai.memory.store import InMemoryMemoryStore
from jarvis_ai.orchestrator.orchestrator import Orchestrator
from jarvis_ai.tasks import InlineDispatcher, InMemoryTasksStore, TaskConflict, TaskRunner, TaskService
from jarvis_ai.tools.registry import build_default_registry
from jarvis_ai.user_settings import InMemoryUserSettingsStore


class LLM(StubLLMProvider):
    """Scripted turns, remembering what it was told and which bot was billed."""

    def __init__(self, *turns: AgentTurn, plan: str = "") -> None:
        super().__init__()
        self.turns, self.plan = list(turns), plan
        self.systems: list[str] = []
        self.billed: list[str | None] = []

    async def agent_turn(self, messages, tools):
        self.systems.append(messages[0]["content"])
        self.billed.append(current_scope().bot_id)
        return self.turns.pop(0) if self.turns else AgentTurn(text="ok")

    async def complete(self, prompt, *, system=None):
        self.systems.append(system or "")
        self.billed.append(current_scope().bot_id)
        return self.plan


class World:
    def __init__(self, llm: LLM | None = None) -> None:
        self.llm = llm or LLM()
        self.store = InMemoryBotsStore()
        self.memory = InMemoryMemoryStore()
        self.chats = InMemoryConversationsStore()
        self.tasks_store = InMemoryTasksStore()
        self.pending = InMemoryPendingActionsStore()
        self.billing = Billing(InMemoryBillingStore())
        self.bots = Bots(self.store, memory=self.memory, conversations=self.chats, tasks=self.tasks_store)
        registry = build_default_registry()
        shared = dict(memory=self.memory, pending_actions=self.pending, billing=self.billing, bots=self.bots)
        self.chat = Orchestrator(llm=self.llm, tools=registry, conversations=self.chats, **shared)
        runner = TaskRunner(self.tasks_store, planner_llm=self.llm, registry=registry, **shared)
        self.dispatch = InlineDispatcher(runner)
        self.tasks = TaskService(self.tasks_store, runner, self.pending, self.dispatch, self.billing, self.bots)

    async def bot(self, name="Launch Bot", job="Runs launches", limit=50, user="u") -> str:
        return (await self.bots.create(user, name, job, "#112233", limit))["id"]

    def spend(self, bot_id: str | None, usd: str) -> None:
        self.store.spent[("u", bot_id)] = (Decimal(usd), 0)


def tool(name: str, /, **args) -> AgentTurn:
    return AgentTurn(tool_calls=[ToolCall(id="c1", name=name, arguments=args)])


# ---------- chat ----------


@pytest.mark.asyncio
async def test_each_bot_has_its_own_chats_and_persona() -> None:
    w = World()
    launch = await w.bot()
    main = await w.chat.chat("hello", None, user_id="u")
    first = await w.chat.chat("hello", None, user_id="u", bot_id=launch)
    assert "Launch Bot" not in w.llm.systems[0]
    assert "you are Launch Bot" in w.llm.systems[1] and "Runs launches" in w.llm.systems[1]
    assert w.llm.billed == [None, launch]

    async def ids(bot_id):
        return [c["id"] for c in await w.chat.list_conversations_for_user("u", bot_id=bot_id)]

    assert await ids(None) == [main["conversation_id"]] and await ids(launch) == [first["conversation_id"]]
    # A chat stays with its bot, whatever the request says.
    await w.chat.chat("more", first["conversation_id"], user_id="u")
    assert "you are Launch Bot" in w.llm.systems[-1] and w.llm.billed[-1] == launch


@pytest.mark.asyncio
async def test_other_peoples_bots_do_not_exist() -> None:
    w = World()
    launch = await w.bot(user="someone")
    assert (await w.chat.chat("hi", None, user_id="u", bot_id=launch))["status_code"] == 404
    with pytest.raises(LookupError):
        await w.tasks.create("u", "do it", bot_id=launch)
    for call in (w.bots.update("u", launch, name="Mine"), w.bots.delete("u", launch)):
        with pytest.raises(LookupError):
            await call


# ---------- memory ----------


@pytest.mark.asyncio
async def test_memory_is_separate() -> None:
    w = World(LLM(tool("remember_fact", content="Launches go out on Thursdays"), AgentTurn(text="Noted")))
    launch = await w.bot()
    await w.memory.add_fact("u", "Launches need a vegetarian lunch")
    await w.chat.chat("remember that launches go out on Thursdays", None, user_id="u", bot_id=launch)
    view = w.memory.for_bot(launch)
    assert [f.content for f in await view.list("u")] == ["Launches go out on Thursdays"]
    assert [f.content for f in await w.memory.list("u")] == ["Launches need a vegetarian lunch"]
    assert len(await w.memory.list("u", every_bot=True)) == 2

    await w.chat.chat("when do launches happen?", None, user_id="u", bot_id=launch)
    assert "Thursdays" in w.llm.systems[-1] and "vegetarian" not in w.llm.systems[-1]
    await w.chat.chat("when do launches happen?", None, user_id="u")
    assert "vegetarian" in w.llm.systems[-1] and "Thursdays" not in w.llm.systems[-1]

    assert await view.forget_all("u") == 1
    assert len(await w.memory.list("u")) == 1
    await view.add_fact("u", "again")
    assert await w.memory.forget_all("u") == 2  # the main one forgets everything


@pytest.mark.asyncio
async def test_a_bot_cannot_wipe_the_others_memories() -> None:
    w = World(LLM(tool("forget_all_memories"), AgentTurn(text="Done")))
    launch = await w.bot()
    await w.memory.add_fact("u", "main fact")
    await w.memory.for_bot(launch).add_fact("u", "bot fact")
    asked = await w.chat.chat("forget everything", None, user_id="u", bot_id=launch)
    await w.chat.approve_action(asked["pending_action"]["action_id"], "u")
    assert [f.content for f in await w.memory.list("u", every_bot=True)] == ["main fact"]


@pytest.mark.asyncio
async def test_learning_from_chats_goes_to_the_right_bot() -> None:
    w = World()
    launch = await w.bot()
    conv = await w.chats.create_conversation("u", bot_id=launch)
    await w.chats.append_message("u", conv, "user", "My plumber is Raj, number 555-0100")
    jobs = InMemoryJobQueue()
    job = await jobs.enqueue(
        kind="memory_extract", user_id="u", run_at=datetime.now(timezone.utc), payload={"conversation_id": conv}
    )
    await MemoryExtractHandler(w.memory, w.chats, InMemoryUserSettingsStore(), w.llm, None)(job)
    assert await w.memory.list("u") == [] and len(await w.memory.for_bot(launch).list("u")) == 1


# ---------- limits and pausing ----------


@pytest.mark.asyncio
async def test_daily_limit_and_pause() -> None:
    w = World()
    launch = await w.bot(limit=50)
    w.spend(launch, "0.56")  # ₹49.28
    assert "status_code" not in await w.chat.chat("hi", None, user_id="u", bot_id=launch)
    w.spend(launch, "0.57")  # ₹50.16
    before = (await w.billing.overview("u"))["today"]["messages"]["used"]
    stopped = await w.chat.chat("hi", None, user_id="u", bot_id=launch)
    assert stopped["status_code"] == 409 and "limit of ₹50" in stopped["error"]
    assert (await w.billing.overview("u"))["today"]["messages"]["used"] == before
    with pytest.raises(BotUnavailable):
        await w.tasks.create("u", "do it", bot_id=launch)
    assert "status_code" not in await w.chat.chat("hi", None, user_id="u")  # others carry on

    await w.bots.update("u", launch, daily_limit_inr=None, paused=True)
    assert "paused" in (await w.chat.chat("hi", None, user_id="u", bot_id=launch))["error"]
    await w.bots.update("u", launch, paused=False)
    assert "status_code" not in await w.chat.chat("hi", None, user_id="u", bot_id=launch)


@pytest.mark.asyncio
async def test_paused_bot_does_nothing_even_if_approved() -> None:
    w = World(LLM(tool("forget_all_memories"), AgentTurn(text="Done")))
    launch = await w.bot()
    await w.memory.for_bot(launch).add_fact("u", "bot fact")
    asked = await w.chat.chat("forget everything", None, user_id="u", bot_id=launch)
    action = asked["pending_action"]["action_id"]
    await w.bots.update("u", launch, paused=True)
    assert (await w.chat.approve_action(action, "u"))["status_code"] == 409
    assert len(await w.memory.for_bot(launch).list("u")) == 1
    await w.bots.update("u", launch, paused=False)  # still waiting, so it can go ahead now
    assert (await w.chat.approve_action(action, "u"))["status"] == "executed"


# ---------- tasks ----------

PLAN = '{"title": "Launch", "steps": [{"name": "One"}, {"name": "Two"}]}'


@pytest.mark.asyncio
async def test_task_runs_as_its_bot() -> None:
    w = World(LLM(tool("remember_fact", content="Rahul reviews copy"), plan=PLAN))
    launch = await w.bot()
    task = await w.tasks.create("u", "plan the launch", bot_id=launch)
    await w.dispatch.drain()
    task = await w.tasks.get("u", task.id)
    assert (task.status, task.bot_id) == ("done", launch), task.error
    assert set(w.llm.billed) == {launch} and all("you are Launch Bot" in s for s in w.llm.systems)
    assert len(await w.memory.for_bot(launch).list("u")) == 1 and await w.memory.list("u") == []
    w.tasks._billing = None
    main_id = (await w.bots.overview("u"))[0]["id"]
    assert (await w.tasks.create("u", "2+2", bot_id=main_id)).bot_id is None


@pytest.mark.asyncio
async def test_limit_stops_a_running_task_and_it_can_continue() -> None:
    w = World(LLM(plan=PLAN))
    launch = await w.bot()
    w.tasks._billing = None
    original = w.llm.agent_turn

    async def expensive(messages, tools):
        w.spend(launch, "1")
        return await original(messages, tools)

    w.llm.agent_turn = expensive
    task = await w.tasks.create("u", "plan the launch", bot_id=launch)
    await w.dispatch.drain()
    task = await w.tasks.get("u", task.id)
    assert task.status == "failed" and "limit of ₹50" in task.error
    assert [s.status for s in task.steps] == ["done", "done", "pending"]
    with pytest.raises(BotUnavailable):
        await w.tasks.retry("u", task.id)
    await w.bots.update("u", launch, daily_limit_inr=500)
    await w.tasks.retry("u", task.id)
    await w.dispatch.drain()
    assert (await w.tasks.get("u", task.id)).status == "done"


@pytest.mark.asyncio
async def test_paused_bot_task_approval_waits() -> None:
    w = World(LLM(tool("forget_all_memories"), plan='{"steps": [{"name": "Clean up"}]}'))
    launch = await w.bot()
    task = await w.tasks.create("u", "clean up", bot_id=launch)
    await w.dispatch.drain()
    task = await w.tasks.get("u", task.id)
    assert task.status == "waiting"
    await w.bots.update("u", launch, paused=True)
    with pytest.raises(TaskConflict, match="paused"):
        await w.tasks.approve_action(task.waiting_step().action_id, "u")
    await w.bots.update("u", launch, paused=False)
    await w.tasks.approve_action(task.waiting_step().action_id, "u")


# ---------- managing ----------


@pytest.mark.asyncio
async def test_delete_removes_only_that_bots_things() -> None:
    w = World()
    launch, other = await w.bot(), await w.bot("Other")
    w.tasks._billing = None
    for scope in (launch, other, None):
        await w.chat.chat("hi", None, user_id="u", bot_id=scope)
        await w.tasks.create("u", "2+2", bot_id=scope)
        await (w.memory.for_bot(scope) if scope else w.memory).add_fact("u", "fact")
    await w.dispatch.drain()
    await w.bots.delete("u", launch)
    assert [b["name"] for b in await w.bots.overview("u")] == ["Jarvis", "Other"]
    assert {t.bot_id for t in await w.tasks.list("u")} == {other, None}
    assert {f.bot_id for f in await w.memory.list("u", every_bot=True)} == {other, None}
    assert await w.chats.list_conversations("u", bot_id=launch) == []
    assert len(await w.chats.list_conversations("u", bot_id=other)) == 1


@pytest.mark.asyncio
async def test_main_bot_rules() -> None:
    w = World()
    [main] = await w.bots.overview("u")
    assert main["is_main"] and main["daily_limit_inr"] is None
    assert len(await w.bots.overview("u")) == 1
    with pytest.raises(BotUnavailable):
        await w.bots.update("u", main["id"], paused=True)
    with pytest.raises(BotUnavailable):
        await w.bots.delete("u", main["id"])
    await w.bots.update("u", main["id"], name="Friday")
    await w.chat.chat("hi", None, user_id="u")
    assert "calls you Friday" in w.llm.systems[-1]
    for i in range(19):
        await w.bot(f"b{i}")
    with pytest.raises(BotUnavailable, match="up to 20"):
        await w.bot()


def test_routes() -> None:
    base, me, other = "/api/v1/bots", {"X-User-ID": "bot-user"}, {"X-User-ID": "bot-other"}
    with TestClient(app) as client:
        assert client.get(base).status_code == 401
        [main] = client.get(base, headers=me).json()
        made = client.post(base, json={"name": " Launch Bot ", "job": "Runs launches"}, headers=me)
        assert made.status_code == 201
        bot = made.json()
        assert (bot["name"], bot["daily_limit_inr"], bot["spent_today_inr"]) == ("Launch Bot", 50, 0)
        for bad in ({"name": "  "}, {"name": "x", "color": "red"}, {"name": "x", "daily_limit_inr": 0}):
            assert client.post(base, json=bad, headers=me).status_code == 422
        url = f"{base}/{bot['id']}"
        changed = client.patch(url, json={"daily_limit_inr": None}, headers=me).json()
        assert (changed["name"], changed["daily_limit_inr"]) == ("Launch Bot", None)
        assert client.patch(url, json={"name": "Mine"}, headers=other).status_code == 404
        assert client.delete(f"{base}/{main['id']}", headers=me).status_code == 409

        said = client.post("/api/v1/chat", json={"message": "hi", "bot_id": bot["id"]}, headers=me)
        assert said.status_code == 200
        # Without a database the bot is remembered in the chat id; other ids mean the main bot.
        assert said.json()["conversation_id"].endswith(bot["id"])
        assert client.post("/api/v1/chat", json={"message": "hi", "conversation_id": "x"}, headers=me).status_code == 200
        assert client.post("/api/v1/chat", json={"message": "hi", "bot_id": bot["id"]}, headers=other).status_code == 404
        for path in ("conversations", "memories"):
            assert client.get(f"/api/v1/{path}?bot_id={bot['id']}", headers=me).status_code == 200
            assert client.get(f"/api/v1/{path}?bot_id={bot['id']}", headers=other).status_code == 404
        assert client.delete(f"/api/v1/memories?bot_id={bot['id']}", headers=me).json() == {"deleted": 0}
        client.patch(url, json={"paused": True}, headers=me)
        assert client.post("/api/v1/tasks", json={"request": "2+2", "bot_id": bot["id"]}, headers=me).status_code == 409
        assert client.delete(url, headers=me).status_code == 204
        assert len(client.get(base, headers=me).json()) == 1
