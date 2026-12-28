"""Tasks about facts instead of news, several names to cover, and a bot whose standing job differs from the task."""

import json

import pytest

from jarvis_ai.bots import Bot, bot_prompt
from jarvis_ai.tasks.goal import EACH_SUBJECT, MAX_SEARCHES, _kept_for, _marks, _official, _same, named_in, new_goal
from jarvis_ai.tasks.planner import Plan, asked_for, drifted, is_news
from jarvis_ai.web.search import SearchResult
from tests.unit.test_goal import LLM, World, act, finish

JOB = 'Compare what OpenAI, Google and xAI announced. Also find the price of "Grok Bot Harvest Edition".'
SHOPS = "Compare what Zepto, Blinkit and Swiggy Instamart announced in the last 10 days. Find at least 4 news items."
HOSTS = "I need a server with 4 GB RAM. Compare Hetzner and AWS Lightsail: plan name and monthly price, with links."
HETZNER, AWS, BLOG = "https://hetzner.com/cloud", "https://aws.amazon.com/lightsail/pricing", "https://aws.amazon.com/what-is"


class Hosts(World):
    """Pages by address. The search finds all of them."""

    def __init__(self, llm, pages, plan, **more) -> None:
        super().__init__(llm, **more)
        usual, self.read = llm.complete, []

        async def complete(message, system=None, **kw):
            if "plan background tasks" in system:
                self.planned = system
                return json.dumps(plan(system) if callable(plan) else plan)
            if "take notes" in system:
                return "\n".join(f"- {text}" for text in pages.values() if text in message)
            return await usual(message, system=system, **kw)

        async def search(user_id, query, recent=None):
            self.web.searches += 1
            return [SearchResult(title="Page", url=u, snippet="") for u in pages]

        async def read(user_id, url):
            self.read.append(url)
            return "Page", pages[url] + " " + "x " * 700, []

        llm.complete, self.web.search, self.web.read_with_links = complete, search, read


def hosts_plan(**more):
    return {"title": "Servers", "done_when": ["Price of each"], "subjects": ["Hetzner", "AWS Lightsail"], **more}


def test_news_layout_only_for_news() -> None:
    assert not is_news(HOSTS) and is_news(SHOPS) and is_news(JOB)
    assert is_news("Compare the latest phone prices") and is_news("¿Qué ha pasado en Goa?")
    assert not is_news("Which budget phone should I buy?")
    assert asked_for(SHOPS, 4) == 4 and asked_for("Find three cafes", 3) == 3
    assert asked_for(HOSTS, 2) == asked_for(HOSTS, 4) == asked_for(SHOPS, 10) == asked_for(SHOPS, 0) == 0


def test_a_plan_about_the_job_is_noticed() -> None:
    assert drifted(Plan(done_when=["5 announcements from OpenAI, Google and xAI"]), SHOPS, JOB)
    assert not drifted(Plan(done_when=["4 items on Zepto, Blinkit and Swiggy Instamart"]), SHOPS, JOB)
    assert not drifted(Plan(done_when=["What Notion posted this week"]), "What is new this week?", "Track Notion for me")
    told = bot_prompt(Bot(id="b", user_id="u", name="Scout", job="Track bills. Ask before emailing."), on_task=True)
    assert "Ask before emailing." in told and "comes first" in told


@pytest.mark.asyncio
async def test_the_request_beats_the_job() -> None:
    from tests.unit.test_goal import Bots

    bots = Bots()
    bots.bot = bots.bot.model_copy(update={"job": JOB}) if hasattr(bots.bot, "model_copy") else __import__("dataclasses").replace(bots.bot, job=JOB)
    plan = lambda system: {"title": "T", "done_when": ["What OpenAI and xAI announced" if JOB in system else "What Zepto, Blinkit and Swiggy Instamart announced"]}
    w = Hosts(LLM([finish("Nothing."), finish("Nothing.")]), {}, plan, bots=bots)
    task = await w.start(SHOPS)
    assert task.goal["done_when"] == ["What Zepto, Blinkit and Swiggy Instamart announced"]


def test_names_and_their_own_sites() -> None:
    assert named_in('Compare Hetzner and Vultr. Find "Hetzner Falcon Mini".', ["Hetzner", "Hetzner Falcon Mini", "Azure"]) == ["Hetzner", "Vultr"]
    assert named_in(HOSTS, []) == ["Hetzner", "AWS Lightsail"] and named_in(SHOPS, []) == ["Zepto", "Blinkit", "Swiggy Instamart"]
    assert named_in(JOB, ["OpenAI"]) == ["OpenAI", "Google", "xAI"] and named_in("Find a cafe. Then book it.", []) == []
    marks = _marks(["AWS Lightsail", "AWS EC2", "xAI"])
    assert marks == {"AWS Lightsail": {"lightsail"}, "AWS EC2": {"ec2"}, "xAI": {"xai"}}
    assert _official(AWS, {"aws"}) and _official("https://x.ai/news", {"xai"}) and not _official("https://cloudtier.io/hetzner", {"hetzner"})


@pytest.mark.asyncio
async def test_a_comparison_stays_whole_and_reads_each_official_page() -> None:
    pages = {HETZNER: "Hetzner CX23 costs 5.99 and runs in Finland", BLOG: "AWS explained", AWS: "AWS Lightsail 4 GB costs 24 dollars"}
    answer = f"### Hetzner\n- **Plan:** CX23 at 5.99 [page]({HETZNER})\n\n### AWS Lightsail\n- **Plan:** 4 GB at 24 dollars [page]({AWS})\n\nTake Hetzner."
    first = finish("Hetzner CX23 costs 5.99.", ("Hetzner CX23 costs 5.99", "none", HETZNER))
    done = finish(answer, ("Hetzner CX23 costs 5.99", "none", HETZNER), ("AWS Lightsail 4 GB costs 24 dollars", "none", AWS))
    w = Hosts(LLM([act("web_search", query="servers"), first, done, done]), pages, hosts_plan(since="2026-11-26", at_least=2))
    task = await w.start(HOSTS)
    assert w.read == [HETZNER, AWS]  # the pricing page, not the other one
    assert task.result == answer and task.goal["since"] == "" and task.goal["at_least"] == 0


@pytest.mark.asyncio
async def test_a_name_without_anything_is_admitted() -> None:
    done = finish("Hetzner CX23 costs 5.99.", ("Hetzner CX23 costs 5.99", "none", HETZNER))
    w = Hosts(LLM([act("read_page", url=HETZNER), done]), {HETZNER: "Hetzner CX23 costs 5.99"}, hosts_plan())
    task = await w.start(HOSTS)
    assert task.result.startswith("**I couldn’t confirm anything about AWS Lightsail.**")


@pytest.mark.asyncio
async def test_contradictions_are_sent_back_then_shown() -> None:
    page = "Hetzner CX23 regions are Finland and Germany"
    wrong = {"report": "Hetzner CX23 region is Singapore", "notes": page}
    said = finish("Hetzner CX23 region is Singapore. AWS Lightsail too.")
    for rounds, shown in (([[wrong]] * 3, True), ([[wrong]], False), ([[{**wrong, "notes": "It is only in Peru"}]] * 3, False)):
        w = Hosts(LLM([act("read_page", url=HETZNER), said]), {HETZNER: page}, hosts_plan())
        w.llm.wrong = [list(r) for r in rounds]
        task = await w.start(HOSTS)
        assert ("### Check these first" in task.result) is shown
        assert any("but your notes say" in s for s in w.llm.seen) is (rounds[0][0]["notes"] == page)


@pytest.mark.asyncio
async def test_unread_recent_pages_are_opened_before_a_thin_result() -> None:
    from datetime import datetime, timedelta, timezone

    day = (datetime.now(timezone.utc) - timedelta(days=2)).date().isoformat()
    a, b = "https://a.example/1", "https://b.example/2"
    pages = {a: f"{day} Zepto raised handling fees {a}", b: f"{day} Blinkit received a large tax demand {b}"}
    done = finish("Here.", ("Zepto raised handling fees", day, a))
    w = Hosts(LLM([act("web_search", query="zepto"), act("read_page", url=a), done, done, done, done]), pages,
              {"title": "T", "done_when": ["x"], "at_least": 4, "since": day, "subjects": ["Zepto", "Blinkit"]})
    # Search results long enough to be noted.
    async def search(user_id, query, recent=None):
        return [SearchResult(title=t, url=u, snippet="y " * 300) for u, t in pages.items()]
    w.web.search = search
    task = await w.start(SHOPS)
    assert w.read == [a, b] and task.goal["more"] == 1


@pytest.mark.asyncio
async def test_a_near_miss_tool_name_works_and_keeps_its_rules() -> None:
    w = World(LLM([act("search_web", query="a"), act("page_read", url="https://rival.example/news"), finish("Done.")]))
    task = await w.start()
    assert [s.tool for s in task.steps[1:3]] == ["web_search", "read_page"] and task.goal["refused"] == 0
    assert w.runner._goals._tool_name("email_send") == "email_send"  # not set up here


@pytest.mark.asyncio
async def test_false_alarms_are_dropped() -> None:
    page = "Hetzner CX23 regions are Finland and Germany"
    said = finish("Hetzner CX23 region is Singapore. AWS Lightsail too.")
    for report, agreed in (("Hetzner CX23 region is Singapore", []), ("AWS Lightsail too", [1])):  # not agreed; another subject
        w = Hosts(LLM([act("read_page", url=HETZNER), said]), {HETZNER: page}, hosts_plan())
        w.llm.wrong, w.llm.agreed = [[{"report": report, "notes": page}]] * 3, agreed
        task = await w.start(HOSTS)
        assert "Check these first" not in task.result and task.goal["checks"] == 0 or "your notes say" not in "".join(w.llm.seen)


@pytest.mark.asyncio
async def test_other_sites_are_not_called_official_and_unseen_names_get_no_finding() -> None:
    other = "https://cloudtier.io/hetzner"
    done = finish(f"- **Official Page:** [Hetzner]({other})\n\nAWS Lightsail is fine.", ("The Falcon Mini plan costs 3.49", "none", other))
    w = Hosts(LLM([act("web_search", query="falcon mini"), act("read_page", url=other), done]), {other: "Hetzner plan costs 3.49"}, hosts_plan())
    task = await w.start(f'{HOSTS} And what does "Falcon Mini" cost?')
    assert f"**Page:** [Hetzner]({other}) (not the company’s own site)" in task.result
    assert "3.49" not in task.result and "I couldn’t find “Falcon Mini”" in task.result


def test_searches_are_kept_for_the_names_looked_up_least() -> None:
    from types import SimpleNamespace as N

    step = lambda q: N(tool="web_search", status="done", output="ok", arguments={"query": q})
    task = N(request="", words="", goal=new_goal(["x"], 10, subjects=["Hetzner", "AWS Lightsail"]), steps=[step("falcon mini")] * (MAX_SEARCHES - 2 * EACH_SUBJECT))
    assert _kept_for(task, "falcon") == ["Hetzner", "AWS Lightsail"] and _kept_for(task, "lightsail price") == []
    task.steps += [step("hetzner aws price")] * EACH_SUBJECT
    assert _kept_for(task, "falcon") == []
    assert _same(AWS)


@pytest.mark.asyncio
async def test_an_old_page_is_not_trusted_for_a_price() -> None:
    old, new = "https://hetzner.com/press/new-plans", HETZNER
    pages = {old: "Hetzner CX22 costs 3.79", new: "Hetzner CPX22 costs 26.99", AWS: "AWS Lightsail costs 24"}
    done = finish(f"Hetzner costs 3.79 [page]({old}). AWS Lightsail costs 24 [page]({AWS}).")
    w = Hosts(LLM([act("web_search", query="a"), act("read_page", url=old), act("read_page", url=AWS), done]), pages, hosts_plan())
    usual = w.web.read_with_links

    async def read(user_id, url):
        title, text, found = await usual(user_id, url)
        return title, ("Published: 2024-06-06\n" if url == old else "") + text, found

    w.web.read_with_links = read
    task = await w.start(HOSTS)
    assert w.read == [old, AWS, new] and "page from 6 Jun 2024, so it may be out of date" in task.result
    assert any("its prices may have changed" in s for s in w.llm.seen)


@pytest.mark.asyncio
async def test_search_is_not_offered_once_used_up() -> None:
    offered = []
    w = World(LLM([*(act("web_search", query=f"q{i}") for i in range(MAX_SEARCHES)), finish("Done.")]))
    usual = w.llm.agent_turn

    async def turn(messages, tools):
        offered.append("web_search" in [t["function"]["name"] for t in tools])
        return await usual(messages, tools)

    w.llm.agent_turn = turn
    await w.start()
    assert offered == [True] * MAX_SEARCHES + [False]
