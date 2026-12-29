"""Open-ended tasks: acting, notes, checking, limits, approvals and restarts."""

import json
from decimal import Decimal

import httpx
import openai
import pytest

from jarvis_ai.actions.memory import InMemoryPendingActionsStore
from jarvis_ai.bots import Bot
from jarvis_ai.findings import InMemoryFindings
from jarvis_ai.llm.agent_types import AgentTurn, ToolCall
from jarvis_ai.llm.patience import CHAT_WAITS, patiently
from jarvis_ai.llm.stub import StubLLMProvider
from jarvis_ai.llm.usage import TokenUsage
from jarvis_ai.notes.memory import InMemoryNotesStore
from jarvis_ai.observability.usage_meter import InMemoryUsageMeter
from jarvis_ai.tasks import InlineDispatcher, InMemoryTasksStore, TaskRunner, TaskService
from jarvis_ai.tasks.goal import MAX_ACTIONS, MAX_SEARCHES, describe, unknown_links
from jarvis_ai.tasks.planner import parse_plan
from jarvis_ai.tasks.routes import task_out
from jarvis_ai.tools.registry import build_default_registry
from jarvis_ai.web.page import page_links
from jarvis_ai.web.search import SearchResult, WebError

USER = "u"
PAGE = "https://rival.example/news"
PLAN = {"title": "Rival news", "done_when": ["Three announcements with links"]}


def act(name: str, **args) -> AgentTurn:
    return AgentTurn(tool_calls=[ToolCall(id="c", name=name, arguments=args)])


def finish(result: str, *findings) -> AgentTurn:
    """findings: (text, date, url)"""
    return act("finish", result=result, findings=[dict(zip(("text", "date", "url"), f)) for f in findings])


class LLM(StubLLMProvider):
    """Answers planning, checking and writing up by what it is asked. Each call costs the same."""

    def __init__(self, turns, checks=(), tokens=1000) -> None:
        super().__init__()
        self.turns, self.checks, self.tokens = list(turns), list(checks), tokens
        self.seen: list[str] = []
        self.writes = 0
        self.wrong: list[list[dict]] = []
        self.agreed = [1]
        self.findings: list[dict] = []
        self.remembered: list[str] = []

    @property
    def model(self) -> str:
        return "gpt-4o"  # has a price

    async def _spend(self, op):
        await self._record_usage(op, TokenUsage(input_tokens=self.tokens))

    async def complete(self, message, system=None):
        await self._spend("complete")
        if "plan background tasks" in system:
            return json.dumps(PLAN)
        if "check a finished background task" in system:
            return json.dumps({"missing": self.checks.pop(0) if self.checks else []})
        if "compare a report with the notes" in system:
            return json.dumps({"wrong": self.wrong.pop(0) if self.wrong else []})
        if "numbered pairs" in system:
            return json.dumps({"yes": self.agreed})
        if "take notes" in system:
            return "- 21 December: voice mode launched"
        if "should remember" in system:
            self.remembered.append(message)
            return json.dumps({"findings": self.findings})
        self.writes += 1
        return "Written from notes."

    async def agent_turn(self, messages, tools):
        await self._spend("agent_turn")
        self.seen.append(messages[-1]["content"])
        turn = self.turns.pop(0) if len(self.turns) > 1 else self.turns[0]
        return turn(len(self.seen)) if callable(turn) else turn


class Web:
    def __init__(self) -> None:
        self.searches = 0

    def allow(self, *_): ...

    async def search(self, user_id, query):
        self.searches += 1
        return [SearchResult(title="News", url=PAGE, snippet="New things")]

    async def read_with_links(self, user_id, url):
        return "News", "Launched voice mode on 21 December. " + "x" * 3000, [("Voice mode", "https://rival.example/voice")]


class Bots:
    def __init__(self, run_limit=10, today=None, rules=None) -> None:
        self.bot, self.today = Bot(id="b", user_id=USER, name="Scout", run_limit_inr=run_limit, rules=rules or {}), today

    async def ready(self, *_):
        return self.bot

    resolve = ready

    async def left_today(self, *_):
        return self.today


class World:
    def __init__(self, llm, bots=None) -> None:
        self.llm, self.web, self.notes = llm, Web(), InMemoryNotesStore()
        llm.meter = InMemoryUsageMeter()
        self.findings = InMemoryFindings()
        self.store, self.pending = InMemoryTasksStore(), InMemoryPendingActionsStore()
        self.runner = TaskRunner(
            self.store, planner_llm=llm, registry=build_default_registry(web=True), pending_actions=self.pending,
            web=self.web, notes=self.notes, bots=bots or Bots(), findings=self.findings,
        )
        self.dispatch = InlineDispatcher(self.runner)
        self.tasks = TaskService(self.store, self.runner, self.pending, self.dispatch)

    async def start(self, request="find what my rival announced"):
        self.id = (await self.tasks.create(USER, request, bot_id="b")).id
        await self.dispatch.drain()
        return await self.task()

    async def task(self):
        return await self.store.get(USER, self.id)


@pytest.mark.asyncio
async def test_works_until_the_goal_is_met() -> None:
    w = World(LLM([act("web_search", query="rival news"), act("read_page", url=PAGE),
                   finish("Voice mode is out.", ("Voice mode launched", "2026-12-21", PAGE))]))
    task = await w.start()
    assert task.status == "done" and task.result == f"Voice mode is out.\n\n### What I found\n- **21 Dec 2026**: Voice mode launched [rival.example]({PAGE})" and task.title == "Rival news"
    assert [s.name for s in task.steps[1:]] == ["Search the web for “rival news”", "Read rival.example/news", "Check the result"]
    assert task.goal["notes"][1] == f"Read rival.example/news ({PAGE})\n- 21 December: voice mode launched"
    assert "voice mode launched" in w.llm.seen[2] and "https://rival.example/voice" in w.llm.seen[2]
    assert "xxxx" not in w.llm.seen[2] and task.sources == ["The web"]  # the page itself is not sent again
    assert len(task.steps[2].output) <= 300  # page text is dropped once used
    assert task.cost_usd == sum(e.cost_usd for e in w.llm.meter.events)
    out = task_out(task)
    assert out.goal.limit_inr == 10 and out.goal.stopped is None


@pytest.mark.asyncio
async def test_an_incomplete_result_goes_back_to_work_at_most_twice() -> None:
    w = World(LLM([act("web_search", query="a"), finish("First try")], checks=[["No dates"], ["Still no dates"], ["Never asked"]]))
    task = await w.start()
    assert task.status == "done" and task.goal["checks"] == 2 and w.llm.checks == [["Never asked"]]
    assert "No dates" in w.llm.seen[2]


@pytest.mark.asyncio
async def test_made_up_links_are_sent_back_then_flagged() -> None:
    w = World(LLM([act("web_search", query="a"), finish("See https://made.up/post")]))
    task = await w.start()
    assert "never came up in your work" in w.llm.seen[2]
    assert "couldn’t confirm these links" in task.result and "https://made.up/post" in task.result
    assert unknown_links(f"ok {PAGE}/", {"urls": [PAGE]}, "") == []


@pytest.mark.asyncio
async def test_pages_seen_only_in_search_are_opened_or_marked() -> None:
    cites = finish("Found it.", ("Voice mode launched", "none", PAGE))
    w = World(LLM([act("web_search", query="a"), cites]))
    task = await w.start()
    assert [s.name for s in task.steps[2:]] == ["Read rival.example/news", "Check the result"]
    assert "pages you cited are open now" in w.llm.seen[2] and "voice mode launched" in w.llm.seen[2]
    assert "Not confirmed" not in task.result and task.goal["checks"] == 0
    assert task.cost_usd == sum(e.cost_usd for e in w.llm.meter.events)

    w = World(LLM([act("web_search", query="a"), cites]))

    async def blocked(*_):
        raise WebError("That page can’t be read.")

    w.web.read_with_links = blocked
    task = await w.start()
    assert "### Not confirmed\n- Voice mode launched" in task.result and "only seen in a search preview" in task.result
    assert w.web.searches == 2 and "Search the web for “Voice mode launched”" in [s.name for s in task.steps]  # looked elsewhere


@pytest.mark.asyncio
@pytest.mark.parametrize("bots", [Bots(run_limit=5), Bots(run_limit=100, today=Decimal(5))])
async def test_stops_before_the_limit_and_keeps_what_it_found(bots) -> None:
    # Each call costs 0.88 rupees. `today` stands still here, so the second case checks only that it is read.
    if bots.today is not None:
        bots.left_today = lambda *_: _left(w)
    w = World(LLM([lambda n: act("read_page", url=f"{PAGE}/{n}")], tokens=4000), bots)
    task = await w.start()
    spent = float(task.cost_usd) * 88
    assert task.status == "done" and task.goal["stopped"] == "budget" and "spending limit" in task.result
    assert "Written from notes." in task.result and 3 < spent <= 5


async def _left(w):
    return Decimal(5) - sum((e.cost_usd for e in w.llm.meter.events), Decimal(0)) * 88


@pytest.mark.asyncio
async def test_repeats_are_refused_then_it_writes_up() -> None:
    w = World(LLM([act("web_search", query="same")], tokens=10))
    task = await w.start()
    assert w.web.searches == 2 and task.goal["stopped"] == "stuck" and task.status == "done"


@pytest.mark.asyncio
async def test_action_and_search_limits() -> None:
    w = World(LLM([lambda n: act("web_search", query=f"q{n}") if n <= 12 else act("read_page", url=f"{PAGE}/{n}")], tokens=10))
    task = await w.start()
    assert w.web.searches == MAX_SEARCHES and task.goal["stopped"] == "actions"
    assert len(task.steps) <= MAX_ACTIONS + 2


@pytest.mark.asyncio
async def test_approval_pauses_and_the_work_goes_on_after_yes() -> None:
    w = World(LLM([act("save_note", content="Rival launched voice"), finish("Saved it.")]))
    task = await w.start()
    assert task.status == "waiting" and await w.notes.list_recent(USER) == []
    await w.tasks.approve_action(task.waiting_step().action_id, USER)
    await w.dispatch.drain()
    task = await w.task()
    assert task.status == "done" and task.result == "Saved it." and len(await w.notes.list_recent(USER)) == 1


@pytest.mark.asyncio
async def test_a_tool_the_user_turned_off_is_not_used() -> None:
    w = World(LLM([act("save_note", content="x"), finish("Could not save it.")]), Bots(rules={"save_notes": "never"}))
    task = await w.start()
    assert task.status == "done" and await w.notes.list_recent(USER) == [] and task.steps[1].status == "skipped"


@pytest.mark.asyncio
async def test_restart_carries_on_without_repeating_a_half_done_action() -> None:
    w = World(LLM([act("web_search", query="a"), finish("Done after restart.")]))
    real, w.web.search = w.web.search, None

    async def dies(*_):
        raise KeyboardInterrupt

    w.web.search = dies
    task = await w.tasks.store.create(USER, "t", "find what my rival announced", bot_id="b")
    w.id = task.id
    with pytest.raises(KeyboardInterrupt):
        await w.runner.run(USER, task.id)
    w.web.search = real
    assert (await w.task()).status == "running"
    await w.runner.run(USER, task.id)
    task = await w.task()
    assert task.status == "done" and task.steps[1].status == "skipped" and w.web.searches == 0
    assert "may or may not have happened" in w.llm.seen[1]


@pytest.mark.asyncio
async def test_stopping_the_task_ends_it() -> None:
    w = World(None or LLM([lambda n: act("read_page", url=f"{PAGE}/{n}")], tokens=10))
    read = w.web.read_with_links

    async def stop_on_third(user_id, url):
        if url.endswith("/3"):
            await w.tasks.cancel(USER, w.id)
        return await read(user_id, url)

    w.web.read_with_links = stop_on_third
    created = await w.store.create(USER, "t", "find news", bot_id="b")
    w.id = created.id
    await w.runner.run(USER, w.id)
    assert (await w.task()).status == "cancelled" and len(w.llm.seen) == 3


def _busy(text: str) -> openai.RateLimitError:
    return openai.RateLimitError(text, response=httpx.Response(429, request=httpx.Request("POST", "https://x")), body=None)


@pytest.mark.asyncio
async def test_waits_when_the_model_is_busy_but_not_when_credit_is_gone() -> None:
    waited, tries = [], 0

    async def sleep(seconds):
        waited.append(seconds)

    async def call():
        nonlocal tries
        tries += 1
        if tries < 3:
            raise _busy("Please retry in 47.14s.")
        return "ok"

    assert await patiently(call, sleep) == "ok" and waited == [48.14, 48.14]

    async def broke():
        raise _busy("insufficient_quota")

    with pytest.raises(openai.RateLimitError):
        await patiently(broke, sleep)
    assert len(waited) == 2


def _down() -> openai.InternalServerError:
    return openai.InternalServerError("Error code: 503", response=httpx.Response(503, request=httpx.Request("POST", "https://x")), body=None)


@pytest.mark.asyncio
async def test_waits_when_the_provider_is_down() -> None:
    waited = []

    async def sleep(seconds):
        waited.append(seconds)

    async def down():
        raise _down()

    with pytest.raises(openai.InternalServerError):
        await patiently(down, sleep)
    assert waited == [15, 30, 45]

    # Every call of one chat answer shares the same few short waits.
    waited.clear()
    waits = iter(CHAT_WAITS)
    for _ in range(2):
        with pytest.raises(openai.InternalServerError):
            await patiently(down, sleep, waits)
    assert waited == list(CHAT_WAITS)

    async def next_minute():
        raise _busy("Please retry in 47.14s.")

    with pytest.raises(openai.RateLimitError):  # too long for someone watching
        await patiently(next_minute, sleep, iter(CHAT_WAITS))
    assert waited == list(CHAT_WAITS)

    async def slow():
        raise openai.APITimeoutError(httpx.Request("POST", "https://x"))

    with pytest.raises(openai.APITimeoutError):
        await patiently(slow, sleep)
    assert waited == list(CHAT_WAITS)


def test_plans_names_and_links() -> None:
    registry = build_default_registry()
    assert parse_plan(json.dumps(PLAN), registry).done_when == ["Three announcements with links"]
    assert parse_plan('{"done_when": []}', registry).done_when == []  # falls back to one step
    assert describe("read_page", {"url": "https://www.a.com/b/"}) == "Read a.com/b"
    html = '<nav><a href="/menu">Menu</a></nav><p><a href="/post#x">A <b>post</b></a> <a href="mailto:x@y.z">mail</a> <a href="/post">again</a></p>'
    assert page_links(html, "https://a.com/") == [("A post", "https://a.com/post")]
