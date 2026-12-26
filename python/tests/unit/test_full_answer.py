"""A direct question gets everything that was found, with its limits and sources, in the order asked for."""

import json
from datetime import datetime, timedelta, timezone

import pytest

from jarvis_ai.tasks.planner import only_new
from jarvis_ai.tasks.report import Item, admit_unseen, elsewhere, lost_limit, page_numbers, split_advice
from tests.unit.test_facts import SHOPS, Hosts
from tests.unit.test_goal import LLM, act, finish

SALES, REPORT, LIST = "https://news.example/sales", "https://news.example/report", "https://news.example/list"
DAY = datetime.now(timezone.utc).date() - timedelta(days=2)
SOLD = "Blinkit and Zepto saw Christmas demand rise 15% from a year earlier in some locations this week"
YEARLY = "Swiggy Instamart released its annual shopping report about millions of orders"


def news(turns, at_least=2):
    plan = {"title": "Shops", "done_when": ["News items"], "since": (DAY - timedelta(days=5)).isoformat(), "at_least": at_least,
            "subjects": ["Zepto", "Blinkit", "Swiggy Instamart"]}
    pages = {SALES: SOLD, REPORT: YEARLY}
    w = Hosts(LLM(turns), pages, plan)
    usual = w.llm.complete

    async def complete(message, system=None, **kw):
        if "take notes" in system:
            return "\n".join(f"- {DAY} {text}" for text in pages.values() if text in message) or "NOTHING"
        return await usual(message, system=system, **kw)

    async def read(user_id, url):
        return "Page", f"Published: {DAY}\n{pages[url]} " + "x " * 700, []

    w.llm.complete, w.web.read_with_links = complete, read
    return w


READ = [act("read_page", url=SALES), act("read_page", url=REPORT)]
ONLY_SALES = finish("### 3 things to do first\n1. Stock treats.\n\n### Summary\nDemand is up.",
                    ("Blinkit and Zepto saw Christmas demand rise 15% from a year earlier.", DAY.isoformat(), SALES))


@pytest.mark.asyncio
async def test_news_left_in_the_notes_is_asked_for_and_then_added() -> None:
    w = news([*READ, ONLY_SALES])  # hands in the same thin result every time
    task = await w.start(SHOPS.replace("4", "2"))
    assert "Your notes have more news than your result" in w.llm.seen[3] and REPORT in w.llm.seen[3]
    assert YEARLY in task.result and "I could confirm" not in task.result
    assert "The page says this was only “in some locations”." in task.result
    assert task.result.count("in some locations") == 1
    order = [task.result.index(t) for t in ("### Summary", "### What’s new", "### 3 things to do first")]
    assert order == sorted(order)


@pytest.mark.asyncio
async def test_enough_news_gets_nothing_added() -> None:
    task = await news([*READ, ONLY_SALES], at_least=1).start(SHOPS.replace("4 news items", "1 news item"))
    assert YEARLY not in task.result


@pytest.mark.asyncio
async def test_advice_comes_first_when_asked() -> None:
    task = await news([*READ, ONLY_SALES]).start("Start with the advice. " + SHOPS.replace("4", "2"))
    assert task.result.index("### 3 things to do first") < task.result.index("### What’s new")


def test_lost_limits() -> None:
    assert lost_limit("Blinkit and Zepto saw Christmas demand rise 15%", SOLD) == "in some locations"
    assert lost_limit("In some places Blinkit and Zepto saw Christmas demand rise 15%", SOLD) == ""
    assert lost_limit("Blinkit and Zepto saw Christmas demand rise 40%", SOLD) == ""  # another figure
    assert lost_limit("Eternal got a tax order", SOLD) == ""


def test_a_number_from_another_page_gets_that_page() -> None:
    item = Item("Instamart exited 10 cities, saving up to Rs 1,00,000 crore a year", SALES, None, False, [])
    cited = page_numbers("Instamart closes in ten cities out of 1,00,000 places")  # that 1,00,000 is no money
    line = "Instamart exited 10 cities, saving up to Rs 1,00,000 crore"
    assert elsewhere(item, cited, [(line, LIST, page_numbers("save Rs 1,00,000 crore"))]) == [("Rs 1,00,000 crore", LIST)]
    assert elsewhere(item, cited, [("Oil costs 1,00,000 crore", LIST, ["100000 crore"])]) == []  # the same number about something else
    assert elsewhere(item, page_numbers("Ten cities, Rs 1,00,000 cr"), [(line, LIST, page_numbers(line))]) == []


def test_advice_is_split_off_but_never_the_whole_answer() -> None:
    assert split_advice("Hi.\n\n**What to do first**\n1. A\n\n### News\nB") == ("Hi.\n\n### News\nB", "**What to do first**\n1. A")
    whole = "# News and what to do\nHi.\n\n## News\nB\n\n## Tips\nC"
    assert split_advice(whole) == ("# News and what to do\nHi.\n\n## News\nB", "## Tips\nC")
    assert split_advice("Only words.") == ("Only words.", "")


def test_a_missing_name_is_told_once() -> None:
    told = admit_unseen("*Note:* The price of the Zepto Moonlight Pass could not be found in records. Fees rose.", ["Zepto Moonlight Pass"])
    assert told == "I couldn’t find “Zepto Moonlight Pass” on any page I read, so I can’t say anything about it.\n\nFees rose."


def test_only_what_is_new_when_asked() -> None:
    assert only_new("What did Zepto do since you last told me?") and only_new("Anything you haven't told me yet about Zepto?")
    assert not only_new(SHOPS) and not only_new("What happened since last Monday's launch?".replace("last ", ""))
