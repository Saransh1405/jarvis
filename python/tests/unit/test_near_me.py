"""Something "near me": where the user lives reaches the search, and the answer isn't a list of raw results."""

import json

import pytest

from jarvis_ai.actions.memory import InMemoryPendingActionsStore
from jarvis_ai.llm.agent_types import AgentTurn
from jarvis_ai.memory.recall import NEAR_ME, recall
from jarvis_ai.memory.store import InMemoryMemoryStore
from jarvis_ai.orchestrator.orchestrator import Orchestrator
from jarvis_ai.tasks import InlineDispatcher, InMemoryTasksStore, TaskRunner, TaskService
from jarvis_ai.tools.context import ToolContext
from jarvis_ai.tools.registry import build_default_registry
from tests.unit.test_goal import LLM, USER, Web, act, finish

ASK, HOME = "find best dentist near me", "I live in RT Nagar, Bangalore"
ANSWER = AgentTurn(text="Try Smile Dental in RT Nagar.")


class Planner(LLM):
    def __init__(self, plan, turns) -> None:
        super().__init__(turns)
        self.plan, self.asked, self.systems = plan, [], []

    async def complete(self, message, system=None):
        if "plan background tasks" in system:
            self.asked.append(message)
            return json.dumps(self.plan)
        return await super().complete(message, system)

    async def agent_turn(self, messages, tools):
        self.systems.append(messages[0]["content"])
        return await super().agent_turn(messages, tools)


class Asked(Web):
    def __init__(self) -> None:
        super().__init__()
        self.queries: list[str] = []

    async def search(self, user_id, query):
        self.queries.append(query)
        return await super().search(user_id, query)


async def run(llm, home=HOME):
    memory, web, store, pending = InMemoryMemoryStore(), Asked(), InMemoryTasksStore(), InMemoryPendingActionsStore()
    for n in range(12):
        await memory.add_fact(USER, f"Finds the best dentist jokes funny, number {n}")
    if home:
        await memory.add_fact(USER, home)
    runner = TaskRunner(store, planner_llm=llm, registry=build_default_registry(web=True), web=web, memory=memory,
                        pending_actions=pending)
    dispatch = InlineDispatcher(runner)
    tasks = TaskService(store, runner, pending, dispatch)
    task = await tasks.create(USER, ASK)
    await dispatch.drain()
    return await store.get(USER, task.id), web


def search_plan(query):
    return {"title": "Dentist", "steps": [{"name": "Search", "tool": "web_search", "arguments": {"query": query}}]}


@pytest.mark.asyncio
async def test_the_planner_knows_where_the_user_lives_and_results_become_an_answer() -> None:
    llm = Planner(search_plan("best dentist RT Nagar Bangalore"), [ANSWER])
    task, web = await run(llm)
    assert HOME in llm.asked[0] and HOME in llm.systems[0]
    assert web.queries == ["best dentist RT Nagar Bangalore"]
    assert task.status == "done" and task.result == ANSWER.text  # was the raw list of results
    assert [s.name for s in task.steps] == ["Plan the work", "Search", "Write the answer"]


@pytest.mark.asyncio
async def test_a_planned_near_me_search_is_never_sent() -> None:
    llm = Planner(search_plan("best dentist near me"), [act("web_search", query="best dentist RT Nagar Bangalore"), ANSWER])
    task, web = await run(llm)
    assert web.queries == ["best dentist RT Nagar Bangalore"] and task.result == ANSWER.text


@pytest.mark.asyncio
async def test_open_ended_work_knows_it_too() -> None:
    llm = Planner({"title": "Dentists", "done_when": ["Three dentists with links"]}, [act("web_search", query="dentist RT Nagar"), finish("Found.")])
    task, _ = await run(llm)
    assert task.status == "done" and HOME in llm.seen[0]


@pytest.mark.asyncio
async def test_chat_knows_it_among_many_other_memories() -> None:
    memory = InMemoryMemoryStore()
    await memory.add_fact(USER, HOME)
    for n in range(12):
        await memory.add_fact(USER, f"Finds the best dentist jokes funny, number {n}")
    await memory.add_fact("someone else", "I live in Pune")
    prompt = await Orchestrator(llm=LLM([ANSWER]), memory=memory)._build_system_prompt(USER, ASK)
    assert HOME in prompt and "Pune" not in prompt
    assert HOME not in [f.content for f in await recall(memory, USER, "best dentist jokes")]


@pytest.mark.asyncio
async def test_search_asks_for_a_place_instead_of_guessing() -> None:
    web = Asked()
    out = await build_default_registry(web=True).run("web_search", {"query": "dentists near me"}, ToolContext(user_id=USER, web=web))
    assert out.startswith("Error:") and "area" in out and not web.queries


def test_what_counts_as_near_me() -> None:
    assert all(NEAR_ME.search(t) for t in ("dentist near me", "cafes close to me", "nearest to me", "gyms around my area"))
    assert not any(NEAR_ME.search(t) for t in ("hotels nearby Taj Mahal", "dentist near MG Road", "near message queue", "near media house"))
