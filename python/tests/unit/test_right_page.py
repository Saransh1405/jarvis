"""Pages the work rests on are never forgotten, and a finding must be about the page it links to."""

import json

import pytest

from jarvis_ai.tasks.goal import URLS_LIMIT, GoalRun, new_goal, unknown_links, upgrade
from jarvis_ai.web import WebService
from jarvis_ai.web.search import SearchResult
from tests.unit.test_facts import SHOPS
from tests.unit.test_full_answer import DAY, REPORT, SALES, YEARLY, news
from tests.unit.test_goal import LLM, World, act, finish

DOG = "Blinkit now sells many more product categories such as clothes and phones"  # nothing like the page
TRUE = "Blinkit and Zepto saw Christmas demand rise 15% from a year earlier in some locations"


@pytest.mark.asyncio
async def test_links_on_pages_do_not_push_out_what_was_found_or_opened() -> None:
    first, other = "https://a.example/first", "https://a.example/other"
    w = World(LLM([act("web_search", query="rival"), act("read_page", url=first), act("read_page", url="https://b.example/1"),
                   act("read_page", url="https://b.example/2"), act("read_page", url=other), finish("Done.", ("Voice mode launched", "none", first))]))

    async def search(user_id, query, recent=None):
        return [SearchResult(title="News", url=u, snippet="") for u in (first, other, "https://b.example/1", "https://b.example/2")]

    async def read(user_id, url):
        return "News", "Launched voice mode on 21 December. " + "x" * 700, [(f"Story {i}", f"{url}/{i}") for i in range(URLS_LIMIT)]

    w.web.search, w.web.read_with_links = search, read
    task = await w.start()
    assert {first, other} <= set(task.goal["urls"]) and len(task.goal["urls"]) <= URLS_LIMIT + 4
    assert unknown_links(f"{first} {other}", task.goal, "") == [] and "matched" not in task.result


def test_the_web_service_remembers_a_whole_task() -> None:
    web, goal = WebService(None, None), new_goal(["x"], 10)
    goal["found"] = ["https://a.example/found"]
    GoalRun._keep_urls(goal, [f"https://b.example/{i}" for i in range(900)])
    web.allow("u", *goal["urls"])
    assert web.knows("u", "https://a.example/found") and web.knows("u", "https://b.example/899")
    assert not web.knows("u", "https://b.example/1") and not web.knows("v", "https://a.example/found")


def test_a_running_task_from_before_keeps_its_addresses() -> None:
    goal = new_goal(["x"], 10)
    del goal["found"], goal["other_story"]
    goal["urls"] = ["https://a.example/1"]
    upgrade(goal)
    GoalRun._keep_urls(goal, ["https://a.example/2"])
    assert goal["urls"] == ["https://a.example/1", "https://a.example/2"]


def world(turns, verdict, asked):
    w = news([act("read_page", url=SALES), act("read_page", url=REPORT), *turns])
    usual = w.llm.complete

    async def complete(message, system=None, **kw):
        if "numbered claims" in system:
            asked.append(message)
            return json.dumps({"other_story": verdict})
        return await usual(message, system=system, **kw)

    w.llm.complete = complete
    return w


GOOD = (YEARLY, DAY.isoformat(), REPORT)


@pytest.mark.asyncio
async def test_a_claim_its_page_does_not_make_is_sent_back_and_taken_out() -> None:
    asked: list[str] = []
    w = world([finish("Here.", GOOD, (DOG, DAY.isoformat(), SALES))], [1], asked)
    task = await w.start(SHOPS.replace("4", "2"))
    assert f"{SALES} does not say “{DOG}" in w.llm.seen[3]
    assert "clothes" not in task.result and YEARLY in task.result and "I could confirm 1" in task.result
    assert DOG in asked[0] and YEARLY not in asked[0]  # only the suspect is looked at


@pytest.mark.asyncio
async def test_a_suspect_the_model_clears_stays_and_a_clear_match_is_not_asked_about() -> None:
    asked: list[str] = []
    task = await world([finish("Here.", GOOD, ("Festive shopping jumped at the apps, Blinkit included", DAY.isoformat(), SALES))], [], asked).start(SHOPS.replace("4", "2"))
    assert asked and "Festive shopping jumped" in task.result
    asked.clear()
    await world([finish("Here.", GOOD, (TRUE, DAY.isoformat(), SALES))], [1], asked).start(SHOPS.replace("4", "2"))
    assert asked == []
