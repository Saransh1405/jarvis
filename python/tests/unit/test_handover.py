"""One bot gives part of its work to another and carries on with the answer."""

import json
import os
from datetime import datetime, timezone
from decimal import Decimal
from uuid import uuid4

import pytest

from jarvis_ai.actions.memory import InMemoryPendingActionsStore
from jarvis_ai.bots import Bots
from jarvis_ai.bots.store import InMemoryBotsStore
from jarvis_ai.llm.agent_types import AgentTurn, ToolCall
from jarvis_ai.llm.stub import StubLLMProvider
from jarvis_ai.llm.usage import TokenUsage, add_to_tally, current_scope
from jarvis_ai.notes.memory import InMemoryNotesStore
from jarvis_ai.tasks import InlineDispatcher, InMemoryTasksStore, ReplyWatcher, TaskRunner, TaskService
from jarvis_ai.tasks.handover import TEAM_LABEL, share_of
from jarvis_ai.tasks.models import FOR_A_BOT
from jarvis_ai.tasks.routes import task_out
from jarvis_ai.tools.outside import OUTSIDE_START
from jarvis_ai.tools.registry import build_default_registry
from jarvis_ai.tools.team_tools import _pick

USER = "u"
ASK = "Research bot should find the price, then write a report"
WORK = "Find the price of the Pro plan, with a link"
GIVE = {"name": "Find the price", "tool": "give_to_bot", "arguments": {"bot": "Research bot", "work": WORK}}
WRITE = {"name": "Write the report"}
FOUND = "The Pro plan costs ₹499: https://shop.example/pro"


def act(name: str, **args) -> AgentTurn:
    return AgentTurn(tool_calls=[ToolCall(id=f"c{uuid4().hex[:6]}", name=name, arguments=args)])


def give(bot="Research bot", work=WORK) -> AgentTurn:
    return act("give_to_bot", bot=bot, work=work)


class LLM(StubLLMProvider):
    """Every bot has its own plan and its own turns. The last turn is repeated."""

    def __init__(self, cost="0") -> None:
        super().__init__()
        self.plans: dict[str | None, dict] = {}
        self.turns: dict[str | None, list] = {}
        self.cost = Decimal(cost)
        self.seen: list[tuple[str | None, list[dict], set[str]]] = []
        self.prompts: list[tuple[str | None, str]] = []

    def _spend(self) -> str | None:
        add_to_tally(TokenUsage(10, 10), self.cost)
        return current_scope().bot_id

    async def complete(self, prompt, *, system=None):
        bot = self._spend()
        self.prompts.append((bot, prompt))
        if "plan background tasks" in (system or ""):
            return json.dumps(self.plans[bot])
        return json.dumps({"missing": [], "wrong": [], "yes": [], "findings": []})

    async def agent_turn(self, messages, tools):
        bot = self._spend()
        self.seen.append((bot, json.loads(json.dumps(messages)), {t["function"]["name"] for t in tools}))
        turns = self.turns[bot]
        turn = turns.pop(0) if len(turns) > 1 else turns[0]
        return turn() if callable(turn) else turn


class World:
    def __init__(self, cost="0") -> None:
        self.llm = LLM(cost)
        self.bots_store, self.store = InMemoryBotsStore(), InMemoryTasksStore()
        self.pending, self.notes = InMemoryPendingActionsStore(), InMemoryNotesStore()
        self.bots = Bots(self.bots_store, tasks=self.store, usd_inr=100)
        self.runner = TaskRunner(
            self.store, planner_llm=self.llm, registry=build_default_registry(tasks=True, team=True), pending_actions=self.pending,
            bots=self.bots, notes=self.notes, usd_inr=100,
        )
        self.dispatch = InlineDispatcher(self.runner)
        self.tasks = TaskService(self.store, self.runner, self.pending, self.dispatch, None, self.bots)
        self.watcher = ReplyWatcher(self.store, google=None, pending_actions=self.pending, dispatch=self.dispatch)

    async def team(self, limit=10):
        self.writer = (await self.bots.create(USER, "Writing bot", "Writes reports", "#112233", 50, limit))["id"]
        self.researcher = (await self.bots.create(USER, "Research bot", "Finds facts online", "#112233", 50))["id"]
        self.llm.plans = {self.writer: {"title": "Report", "steps": [GIVE, WRITE]}, self.researcher: {"steps": [{"name": "Look"}]}}
        self.llm.turns = {self.writer: [AgentTurn(text="The report")], self.researcher: [AgentTurn(text=FOUND)]}
        return self

    async def start(self, request=ASK):
        self.id = (await self.tasks.create(USER, request, bot_id=self.writer)).id
        await self.dispatch.drain()
        return await self.task()

    async def task(self):
        return await self.store.get(USER, self.id)

    async def helpers(self):
        return await self.store.children(USER, [self.id])

    def told(self, bot):
        return [m for b, m, _ in self.llm.seen if b == bot]


@pytest.mark.asyncio
async def test_a_planned_handover_brings_one_report_back() -> None:
    w = await World(cost="0.01").team()
    task = await w.start()
    assert task.status == "done" and task.result == "The report"
    [helper] = await w.helpers()
    assert (helper.status, helper.bot_id, helper.request, helper.source) == ("done", w.researcher, WORK, "bot")
    # The writer sees the findings as information, and the researcher only what it was handed.
    seen = w.told(w.writer)[0][0]["content"]
    assert FOUND in seen and OUTSIDE_START in seen
    theirs = json.dumps(w.told(w.researcher), ensure_ascii=False) + "".join(p for b, p in w.llm.prompts if b == w.researcher)
    assert WORK in theirs and FOR_A_BOT.split(".")[0] in theirs and "then write a report" not in theirs
    # Its cost is part of the first task's, and it had a share of that task's limit.
    assert helper.cost_usd == Decimal("0.02") and task.cost_usd == Decimal("0.04")
    assert helper.limit_inr == share_of(Decimal(9))  # one planning call of ₹1 was spent by then
    assert task.sources == [TEAM_LABEL] and task_out(helper).parent_id == task.id


@pytest.mark.asyncio
async def test_the_model_gives_work_in_the_middle_of_a_step_and_goes_on_there() -> None:
    w = await World().team()
    w.llm.plans[w.writer] = {"steps": [WRITE]}
    w.llm.turns[w.writer] = [act("calculator", expression="2+2"), give(), AgentTurn(text="4, and ₹499")]
    task = await w.start("write a report on the price")
    assert task.status == "done" and task.result == "4, and ₹499"
    last = w.told(w.writer)[-1]
    assert [m["role"] for m in last[2:]] == ["assistant", "tool", "assistant", "tool"]  # nothing was done twice
    assert FOUND in last[-1]["content"] and last[-1]["tool_call_id"] == last[-2]["tool_calls"][0]["id"]


@pytest.mark.asyncio
async def test_an_open_ended_task_takes_the_answer_into_its_notes() -> None:
    w = await World(cost="0.01").team()
    w.llm.plans[w.writer] = {"title": "Report", "done_when": ["The price, with a link"]}
    done = act("finish", result="Pro is ₹499 https://shop.example/pro", findings=[{"text": "Pro costs ₹499", "date": "none", "url": "https://shop.example/pro"}])
    w.llm.turns[w.writer] = [give(), done]
    task = await w.start("Compare the price of the Pro plan")
    assert task.status == "done" and "₹499" in task.result and "Not confirmed" not in task.result and task.goal["stopped"] is None
    assert FOUND in task.goal["notes"][0]
    [helper] = await w.helpers()
    step = next(s for s in task.steps if s.tool == "give_to_bot")
    assert step.name.startswith("Research bot: Find the price") and step.cost_usd == helper.cost_usd + Decimal("0.01")
    assert w.llm.seen[-1][1][-1]["content"].count(FOUND) == 1


@pytest.mark.asyncio
async def test_a_helper_cannot_pass_work_on_and_a_request_has_three_at_most() -> None:
    w = await World().team()
    w.llm.plans[w.writer] = {"steps": [WRITE]}
    w.llm.turns[w.writer] = [give(work="a"), give(work="b"), give(work="c"), give(work="d"), AgentTurn(text="Done with three")]
    w.llm.turns[w.researcher] = [give("Writing bot", "write it"), AgentTurn(text=FOUND)]
    task = await w.start()
    assert task.result == "Done with three" and [h.request for h in await w.helpers()] == ["a", "b", "c"]
    offered = {b: [("give_to_bot" in tools) for x, _, tools in w.llm.seen if x == b] for b in (w.writer, w.researcher)}
    assert not any(offered[w.researcher]) and offered[w.writer] == [True, True, True, False, False]
    assert await w.store.children(USER, [h.id for h in await w.helpers()]) == []


@pytest.mark.asyncio
async def test_bots_that_cannot_work_are_not_offered() -> None:
    w = await World().team()
    w.llm.plans[w.writer] = {"steps": [WRITE]}

    async def offered() -> bool:
        w.llm.seen.clear()
        await w.start()
        return "give_to_bot" in w.llm.seen[0][2] and "Research bot: Finds facts online." in w.llm.seen[0][1][0]["content"]

    assert await offered()
    await w.bots.update(USER, w.researcher, paused=True)
    assert not await offered()
    await w.bots.update(USER, w.researcher, paused=False)
    w.bots_store.spent[(USER, w.researcher)] = (Decimal("0.5"), 0)  # its ₹50
    assert not await offered()
    w.bots_store.spent.clear()
    await w.bots.update(USER, w.writer, rules={"give_work": "never"})
    assert not await offered()


@pytest.mark.asyncio
async def test_when_the_helper_fails_the_first_bot_does_it_itself() -> None:
    w = await World().team()

    def broken():
        raise RuntimeError("no luck")

    w.llm.turns[w.researcher] = [broken]
    w.llm.turns[w.writer] = [AgentTurn(text="Found it myself"), AgentTurn(text="The report")]
    task = await w.start()
    assert task.status == "done" and task.result == "The report" and (await w.helpers())[0].status == "failed"
    asked = w.told(w.writer)[0][-1]["content"]
    assert WORK in asked and "no luck" in asked and "Do it yourself" in asked


@pytest.mark.asyncio
async def test_the_helper_asks_the_user_before_it_acts_and_a_no_is_passed_on() -> None:
    for yes in (True, False):
        w = await World().team()
        w.llm.turns[w.researcher] = [act("save_note", content="x"), AgentTurn(text=FOUND)]
        task = await w.start()
        [helper] = await w.helpers()
        assert (task.status, helper.status) == ("watching", "waiting") and task_out(task).pending_action is None
        action = helper.waiting_step().action_id
        await (w.tasks.approve_action(action, USER) if yes else w.tasks.reject_action(action, USER))
        await w.dispatch.drain()
        assert (await w.task()).status == "done"
        assert ("You said no" in json.dumps(w.told(w.writer))) is not yes


@pytest.mark.asyncio
async def test_stopping_the_first_task_stops_its_helpers() -> None:
    w = await World().team()
    w.llm.turns[w.researcher] = [act("save_note", content="x")]
    await w.start()
    await w.tasks.cancel(USER, w.id)
    await w.dispatch.drain()
    [helper] = await w.helpers()
    assert (await w.task()).status == helper.status == "cancelled" and len(w.told(w.writer)) == 0


@pytest.mark.asyncio
async def test_stopping_the_helper_lets_the_first_task_go_on() -> None:
    w = await World().team()
    w.llm.turns[w.researcher] = [act("save_note", content="x")]
    await w.start()
    await w.tasks.cancel(USER, (await w.helpers())[0].id)
    await w.dispatch.drain()
    assert (await w.task()).status == "done" and "don’t start that work again" in w.told(w.writer)[0][-1]["content"]


@pytest.mark.asyncio
async def test_a_deleted_helper_and_a_lost_start_are_noticed() -> None:
    w = await World().team()
    w.llm.turns[w.researcher] = [act("save_note", content="x")]
    await w.start()
    await w.bots.delete(USER, w.researcher)
    await w.store.update(w.id, check_at=datetime.now(timezone.utc))
    await w.watcher.check_due()
    await w.dispatch.drain()
    assert (await w.task()).status == "done" and "was deleted" in json.dumps(w.told(w.writer), ensure_ascii=False)

    w = await World().team()
    sent, real = [], w.dispatch.__call__

    async def lost(task):  # the server stopped before the helper's task was sent off
        sent.append(task)
        if task.parent_id is None:
            await real(task)

    w.runner.dispatch = lost
    assert (await w.start()).status == "watching" and len(sent) == 1
    await w.store.update(w.id, check_at=datetime.now(timezone.utc))
    await w.watcher.check_due()
    await w.dispatch.drain()
    assert (await w.task()).status == "done" and len(await w.helpers()) == 1


@pytest.mark.asyncio
async def test_a_helper_stops_at_its_share_and_the_report_is_still_written() -> None:
    w = await World(cost="0.01").team(limit=10)  # every call costs ₹1
    w.llm.turns[w.researcher] = [lambda: act("calculator", expression="1+1")]
    w.llm.plans[w.researcher] = {"steps": [{"name": f"Part {n}"} for n in range(6)]}
    task = await w.start()
    [helper] = await w.helpers()
    assert helper.status == "done" and "spending limit" in helper.result and helper.cost_usd * 100 <= helper.limit_inr + 1
    assert task.status == "done" and task.result == "The report" and task.cost_usd * 100 <= 10
    assert "spending limit" in json.dumps(w.told(w.writer))


@pytest.mark.asyncio
async def test_a_helpers_words_are_not_the_users() -> None:
    w = await World().team()
    await w.start()
    [helper] = await w.helpers()
    assert helper.own_words == ASK and helper.words == WORK
    await w.store.add_note(USER, helper.id, {"text": "only in rupees", "at": "x"}, ("done",), 9)
    helper = await w.store.get(USER, helper.id)
    assert helper.own_words == f"{ASK}\nonly in rupees" and WORK not in helper.user_asked and WORK in helper.asked


@pytest.mark.asyncio
async def test_a_note_added_while_it_sleeps_is_followed() -> None:
    w = await World().team()
    w.llm.plans[w.writer] = {"steps": [WRITE]}
    w.llm.turns[w.writer] = [give(), AgentTurn(text="The report")]
    w.llm.turns[w.researcher] = [act("save_note", content="x"), AgentTurn(text=FOUND)]
    await w.start()
    await w.tasks.add_note(USER, w.id, "keep it to one line")
    await w.tasks.approve_action((await w.helpers())[0].waiting_step().action_id, USER)
    await w.dispatch.drain()
    assert (await w.task()).status == "done" and "keep it to one line" in w.told(w.writer)[-1][-1]["content"]


def test_names() -> None:
    class B:
        def __init__(self, name):
            self.name = name

    team = [B("Research bot"), B("Sales"), B("Sales bot")]
    assert [_pick(n, team) and _pick(n, team).name for n in ("research", "the Research Bot", "Sales", "sales bot", "x")] == ["Research bot", "Research bot", "Sales", "Sales bot", None]


@pytest.mark.asyncio
@pytest.mark.skipif(not os.getenv("JARVIS_TEST_DATABASE_URL"), reason="needs JARVIS_TEST_DATABASE_URL")
async def test_linked_tasks_in_postgres() -> None:
    from jarvis_ai.db import create_pool, run_migrations
    from jarvis_ai.jobs.repository import JobsRepository
    from jarvis_ai.tasks import JobDispatcher
    from jarvis_ai.tasks.repository import TasksRepository

    pool = await create_pool(os.environ["JARVIS_TEST_DATABASE_URL"])
    try:
        await run_migrations(pool)
        store, user, child_id = TasksRepository(pool), str(uuid4()), str(uuid4())
        first = await store.create(user, "First", "Ask", bot_id="a")
        assert first.parent_id is None and first.limit_inr is None
        child = await store.create(user, "Part", "Work", bot_id="b", source="bot", id=child_id, parent_id=first.id, said="Ask", limit_inr=Decimal("6.30"))
        assert (child.id, child.parent_id, child.said, child.limit_inr) == (child_id, first.id, "Ask", Decimal("6.30"))
        assert [c.id for c in await store.children(user, [first.id])] == [child_id]
        assert await store.children("other", [first.id]) == [] == await store.children(user, [])
        for _ in range(2):
            await JobDispatcher(JobsRepository(pool))(child)
        assert await pool.fetchval("SELECT COUNT(*) FROM scheduled_jobs WHERE user_id = $1", user) == 1
        await store.delete_for_bot(user, "a")
        assert await store.get(user, child_id) is None
    finally:
        await pool.close()
