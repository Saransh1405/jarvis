"""What counts as new, old or unconfirmed is decided in code, from what was really read."""

import json
from datetime import date

import pytest

from jarvis_ai.tasks.goal import _same, _split, new_goal
from jarvis_ai.tasks.planner import is_research, parse_plan
from jarvis_ai.tasks.report import (
    admit_unseen, beside, judge, merge, read_findings, render, shortfall, split_absent, strange_numbers, with_days, without_repeats,
)
from jarvis_ai.tools.registry import build_default_registry
from jarvis_ai.web.dates import find_dates, period_start, published
from tests.unit.test_goal import LLM, PAGE, USER, World, act, finish

TODAY = date(2026, 12, 26)


def item(text="Fact", day="2026-12-25", url=PAGE, **more):
    rules = dict(opened={_same(PAGE)}, seen={_same(PAGE)}, published={}, days={"2026-12-25", "2026-12-08"}, sources=text,
                 today=TODAY, linkless_ok=False, same=_same)
    return judge(read_findings([{"text": text, "date": day, "url": url}]), **{**rules, **more})[0]


def test_dates_are_found_the_way_pages_write_them() -> None:
    for text, expected in {
        "Dec 8, 2026": "2026-12-08", "8th December 2026": "2026-12-08", "26-Jan-2027": "2027-01-26", "/2026/12/22/": "2026-12-22",
        "4 days ago": "2026-12-22", "January 3": "2026-01-03", "Dec 24": "2026-12-24", "2 weeks ago": "2026-12-12",
    }.items():
        assert date.fromisoformat(expected) in find_dates(text, TODAY), text
    assert find_dates("31 February 2026, 45 May, marching 12 orders, version 3-4-5", TODAY) == set()
    assert find_dates("26 January", TODAY, 2027) == {date(2027, 1, 26)}


def test_published_day_of_an_article() -> None:
    assert published('<meta property="article:published_time" content="2026-12-08T05:46:37+00:00">') == "2026-12-08"
    assert published('<meta content="2026-12-08" itemprop="datePublished">') == "2026-12-08"
    assert published('{"datePublished": "2026-12-08T05:46"}') == "2026-12-08"
    assert published('{"datePublished":"2026-12-08"} {"datePublished":"2026-12-09"}') == ""  # a list of articles
    assert published("<p>8 December 2026</p>") == ""


def test_the_page_decides_the_day_not_the_model() -> None:
    page = {"published": {_same(PAGE): "2026-12-08"}}
    assert item(day="2026-12-25", **page).day == item(day="unknown", **page).day == date(2026, 12, 8)
    assert item(day="2026-12-01", **page).day == date(2026, 12, 1)  # it happened before the article
    assert item(day="2026-12-24").day is None  # nothing it read names this day
    assert item(day="2027-03-01", days={"2027-03-01"}).day is None  # news can't be from the future


def test_doubts() -> None:
    assert item().doubts == []
    assert "search preview" in item(opened=set()).doubts[0]
    assert item(url="https://made.up").url == "" and item(url="").doubts == ["no link"]
    assert item(url="", linkless_ok=True).doubts == []  # from an email, say
    assert "99.5" in item("Up 99.5%", sources="Up 12%").doubts[0]
    assert strange_numbers("₹15,000 crore on 8 December 2026, up 12.50%", "a 15000 crore order, 12.5% higher") == []
    assert strange_numbers("Fell 340 points", "fell 34 points") == ["340"]
    assert strange_numbers("The market 45 rose, up from March 12", "") == ["45"]


def test_old_news_never_looks_new() -> None:
    rows = [item("New"), item("Old", "2026-12-08"), item("When", "unknown"), item("Seen", opened=set())]
    text = render("Summary.", rows, date(2026, 12, 25))
    new, older, doubtful = (text.index(t) for t in ("### What’s new", "### Older, for background", "### Not confirmed"))
    assert new < text.index("**25 Dec 2026**: New") < older < text.index("**8 Dec 2026**: Old") < doubtful
    assert doubtful < text.index("**Date unknown**: When") and doubtful < text.index("Seen")
    assert "Nothing I could confirm since 25 Dec 2026." in render("", rows[1:], date(2026, 12, 25))
    assert "### What I found" in render("", rows, None) and render("Only words.", [], None) == "Only words."


@pytest.mark.asyncio
async def test_a_run_labels_an_old_article_and_searches_newer_pages_first(monkeypatch) -> None:
    from datetime import datetime, timedelta, timezone

    today = datetime.now(timezone.utc).date()
    since, old = today - timedelta(days=2), today - timedelta(days=20)
    w = World(LLM([act("web_search", query="rival"), finish("Here.", ("Contract won", today.isoformat(), PAGE))]))
    asked = []

    async def search(user_id, query, recent=None):
        asked.append(recent)
        from jarvis_ai.web.search import SearchResult
        return [] if recent else [SearchResult(title="News", url=PAGE, snippet="Contract won")]

    async def read(user_id, url):
        return "News", f"Published: {old}\nContract won " + "x" * 700, []

    w.web.search, w.web.read_with_links = search, read
    monkeypatch.setitem(__import__("tests.unit.test_goal", fromlist=["PLAN"]).PLAN, "since", since.isoformat())
    task = await w.start()
    assert asked[:2] == ["week", None]  # nothing in the last week, so it looked further back
    assert f"### Older, for background\n- **{old.day} {old:%b %Y}**: Contract won" in task.result
    assert "Nothing I could confirm since" in task.result


@pytest.mark.asyncio
async def test_wrong_numbers_are_sent_back() -> None:
    w = World(LLM([act("read_page", url=PAGE), finish("Up 77%.", ("Voice mode launched", "2026-12-21", PAGE)),
                   finish("Up.", ("Voice mode launched", "2026-12-21", PAGE))]))
    task = await w.start()
    assert "not in your notes, so correct or remove them: 77" in w.llm.seen[2] and "77" not in task.result


def test_the_answer_does_not_tell_each_story_twice() -> None:
    rows = read_findings([{"text": "On December 24, 2026, Yes Bank rose nearly 8% after reports that SMFG plans a bigger stake", "date": "none", "url": ""}])
    answer = (
        "### Brief\n\n#### Summary\nMarkets fell.\n\n#### Stocks\n1. **Yes Bank**: rose nearly 8% on reports of a bigger SMFG stake.\n\n"
        "#### Risks\n- Oil is expensive and could stay so.\n\nSources:\n- [x](https://x.example)"
    )
    assert without_repeats(answer, rows)[0] == "### Brief\n\n#### Summary\nMarkets fell.\n\n#### Risks\n- Oil is expensive and could stay so."
    assert without_repeats(answer, []) == (answer, [])
    told = render("", [item("On December 25, 2026, Yes Bank rose")], None)
    assert "**25 Dec 2026**: Yes Bank rose" in told


def test_lines_left_in_the_answer_are_renumbered_and_dated() -> None:
    rows = read_findings([{"text": "Alpha wins a big rail order in Gujarat", "date": "none", "url": PAGE}])
    answer = f"1. Alpha wins a big rail order\n2. **Beta** [slips]({PAGE}) after results\n3. Gamma\n\nMore\n\n1. Delta"
    assert without_repeats(answer, rows)[0] == f"1. **Beta** [slips]({PAGE}) after results\n2. Gamma\n\nMore\n\n1. Delta"
    line = f"Beta [slips]({PAGE})"
    assert with_days(line, TODAY, lambda url: "2026-12-08") == f"{line} (8 Dec 2026)"
    assert with_days(line, TODAY, lambda url: "") == f"{line} (date unknown)"
    assert with_days(line, None, lambda url: "") == line and with_days("No link", TODAY, lambda url: "") == "No link"


def test_points_under_a_removed_line_keep_their_subject() -> None:
    rows = read_findings([{"text": "OpenAI brings its dots assistant to ChatGPT Plus", "date": "2026-12-25", "url": PAGE}])
    answer = (
        "**Announcements**\n1. **OpenAI (25 Dec):** brings dots assistant to ChatGPT Plus.\n   * *Meaning for you:* find a niche.\n   - *Source:* [x](https://x.example)\n"
        "2. **Other:** something else entirely happened.\n   * *Meaning for you:* watch it."
    )
    left, rows = without_repeats(answer, rows)
    assert left == "**Announcements**\n1. **Other:** something else entirely happened.\n   * *Meaning for you:* watch it."
    items = judge(rows, opened={_same(PAGE)}, seen={_same(PAGE)}, published={}, days={"2026-12-25"}, sources="", today=TODAY,
                  linkless_ok=False, same=_same)
    assert "ChatGPT Plus [rival.example](" in render("", items, None) and render("", items, None).endswith("\n  - *Meaning for you:* find a niche.")
    assert without_repeats("**Announcements**\n- OpenAI brings dots assistant to ChatGPT Plus", rows)[0] == ""


def test_too_few_findings_are_admitted() -> None:
    rows = [item("New"), item("Old", "2026-12-08"), item("Seen", opened=set()), item("When", "unknown")]
    assert shortfall(rows, date(2026, 12, 12), 5) == "You asked for at least 5. I could confirm 1 from 12 Dec 2026 or later."
    assert shortfall(rows, date(2026, 12, 12), 1) == "" == shortfall([], None, 0)
    assert shortfall([], None, 2) == "You asked for at least 2. I could confirm none."
    plan = lambda n: parse_plan(json.dumps({"done_when": ["x"], "at_least": n}), build_default_registry()).at_least
    assert [plan(5), plan("5"), plan(-1), plan(True), plan(99), plan(None)] == [5, 0, 0, 0, 20, 0]


@pytest.mark.asyncio
async def test_too_few_findings_are_sent_back(monkeypatch) -> None:
    monkeypatch.setitem(__import__("tests.unit.test_goal", fromlist=["PLAN"]).PLAN, "at_least", 2)
    one = finish("Here.", ("Voice mode launched", "2026-12-21", PAGE))
    w = World(LLM([act("read_page", url=PAGE), one, one, one]))
    task = await w.start("find 2 things my rival announced")
    assert "Search for others, open their pages" in w.llm.seen[2]
    assert task.result.startswith("**You asked for at least 2. I could confirm 1.**\n\nHere.")


@pytest.mark.asyncio
async def test_failed_searches_are_tried_again_not_counted_and_admitted(monkeypatch) -> None:
    from jarvis_ai.tasks import goal as goals
    from jarvis_ai.web.search import TRY_LATER, WebError

    waits = []

    async def sleep(seconds):
        waits.append(seconds)

    monkeypatch.setattr(goals, "asyncio", __import__("types").SimpleNamespace(sleep=sleep))
    searches = [act("web_search", query=f"q{i}") for i in range(5)]
    w = World(LLM([*searches, finish("I couldn’t find any."), finish("I couldn’t find any.")]))

    async def down(user_id, query, recent=None):
        w.web.searches += 1
        raise WebError(f"No answer. {TRY_LATER}")

    w.web.search = down
    task = await w.start()
    assert waits == [goals.SEARCH_PAUSE] * 4 and w.web.searches == 8  # the fifth isn't tried
    assert any("web search keeps failing" in (s.output or "") for s in task.steps)
    assert "0 of 10 searches (4 more failed)" in w.llm.seen[4]
    assert task.result.startswith("**4 of my 4 web searches got no answer, so I may have missed things.**")


@pytest.mark.asyncio
async def test_a_blocked_page_is_replaced_by_one_with_the_same_story() -> None:
    from jarvis_ai.web.search import SearchResult, WebError

    story = "Rival launched its voice mode assistant for phones"
    for page, replaced in ((f"Today {story} everywhere.", True), ("Something about cooking pasta.", False)):
        cites = finish("Here.", (story, "2026-12-21", PAGE))
        w = World(LLM([act("web_search", query="a"), cites, cites, cites, cites]))

        async def search(user_id, query, recent=None):
            return [SearchResult(title="News", url=PAGE, snippet="21 December 2026"), SearchResult(title="Copy", url="https://copy.example/a")]

        async def read(user_id, url):
            if url == PAGE:
                raise WebError("That site wouldn’t let me read the page (error 401).")
            return "Copy", page + " 21 December 2026", []

        w.web.search, w.web.read_with_links = search, read
        task = await w.start()
        assert ("[copy.example](https://copy.example/a)" in task.result) is replaced
        assert ("Not confirmed" in task.result) is not replaced


@pytest.mark.asyncio
async def test_research_planned_as_steps_becomes_a_goal(monkeypatch) -> None:
    from tests.unit import test_goal

    steps = {"title": "Rivals", "steps": [{"name": "Search", "tool": "web_search", "arguments": {"query": "a"}}, {"name": "Read"}, {"name": "Compare"}]}
    for second, expected in ((test_goal.PLAN, test_goal.PLAN["done_when"]), (steps, None)):
        w = World(LLM([act("read_page", url=PAGE), finish("Nothing."), finish("Nothing."), finish("Nothing.")]))
        plans, usual = [steps, second], w.llm.complete

        async def complete(message, system=None, **more):
            if "plan background tasks" in (system or ""):
                return json.dumps(plans.pop(0))
            return await usual(message, system=system, **more)

        w.llm.complete = complete
        task = await w.start()
        assert plans == [] and task.goal and (expected is None or task.goal["done_when"] == expected)
    lookup = parse_plan(json.dumps({"steps": steps["steps"][:2]}), build_default_registry())
    assert not is_research(lookup)
    twice = parse_plan(json.dumps({"steps": steps["steps"][:1] * 2}), build_default_registry())
    assert is_research(twice)


def test_the_period_in_the_request_decides_what_is_new() -> None:
    for text, start in {
        "announced in the last 14 days": "2026-12-12", "over the past two weeks": "2026-12-12", "from the last week": "2026-12-19",
        "Past month, please": "2026-11-26", "last 3 days or last 5 days": "None", "the latest news": "None", "at last, day one": "None",
    }.items():
        assert str(period_start(text, TODAY)) == start, text


def test_plans_that_only_look_things_up() -> None:
    plan = lambda *names: parse_plan(json.dumps({"steps": [{"name": n} for n in names]}), build_default_registry())
    assert is_research(plan("Search for OpenAI news", "Search for Google news")) and is_research(plan("Find trends", "Compare", "Suggest"))
    for names in (("Search my email for bills", "Find the calendar event", "Sum up"), ("Write a poem", "Shorten it", "Translate it"), ("Find the weather",)):
        assert not is_research(plan(*names)), names


@pytest.mark.asyncio
async def test_one_name_does_not_use_up_all_searches() -> None:
    queries = ['"Grok Bot Harvest"', "Grok Bot Harvest price", "harvest edition of grok bot", '"Grok Bot Harvest" site:x.ai', "Grok Bot news"]
    w = World(LLM([*(act("web_search", query=q) for q in queries), finish("None."), finish("None."), finish("None.")]))
    task = await w.start()
    done = [s.arguments["query"] for s in task.steps if s.tool == "web_search" and s.status == "done"]
    assert done == [*queries[:3], queries[4]]
    assert any("work on the rest" in (s.output or "") for s in task.steps)


def test_no_empty_heading_before_a_rule() -> None:
    rows = read_findings([{"text": "Rival launched voice mode", "date": "none", "url": ""}])
    assert without_repeats("### News\n- Rival launched voice mode\n\n---\n\n### Advice\nWait.", rows)[0] == "### Advice\nWait."


def test_names_keep_their_letters() -> None:
    assert "**25 Dec 2026**: xAI released it" in render("", [item("xAI released it")], None)


def test_plans_and_written_answers() -> None:
    plan = parse_plan(json.dumps({"done_when": ["x"], "since": "2026-12-24"}), build_default_registry())
    assert plan.since == "2026-12-24" and new_goal(["x"], 10, None, "soon")["since"] == ""
    assert _split('```json\n{"result": "Hi", "findings": [{"text": "a"}]}\n```') == ("Hi", [{"text": "a", "date": "unknown", "url": ""}])
    assert _split("Just words {") == ("Just words {", [])
    assert USER


TOPIC = """Quick commerce: Latest News
Petcare brand raises Rs 11.3 crore
It sells through quick commerce platforms.
21 Dec, 2026, 06:02 PM IST
Swiggy shares slide 5% after 25% surge
Analysts see a limited impact from exiting 10 cities.
14 Dec, 2026, 10:24 AM IST
Rs 100 crore boost for Swiggy: 4 reasons why exiting 10 cities could prove beneficial
Swiggy shares rallied after Instamart exited 10 cities, a move that could improve profitability and reduce cash burn.
11 Dec, 2026, 01:59 PM IST
Late entry has worked for Amazon
8 Dec, 2026, 01:00 PM IST"""
EXIT = "Swiggy Instamart exited 10 cities to improve profitability, reduce cash burn, and deliver up to Rs 100 crore in savings, meaning shops regain share"


def test_a_story_in_a_list_gets_the_day_printed_beside_it() -> None:
    page = {"lists": {_same(PAGE): {"text": TOPIC, "links": []}}, "days": {"2026-12-25"}, "sources": EXIT, "since": date(2026, 12, 16)}
    assert beside(EXIT, TOPIC, TODAY) == {date(2026, 12, 11), date(2026, 12, 14)}
    assert item(EXIT, "2026-12-25", **page).day == date(2026, 12, 14)  # before the 16th either way
    assert item(EXIT, "2026-12-11", **page).day == date(2026, 12, 11)
    assert item(EXIT, "2026-12-25", **{**page, "since": date(2026, 12, 12)}).day is None  # could be on either side
    assert item("Zepto opened a warehouse in Pune for vegetables", "2026-12-25", **page).day is None  # not on the page
    changelog = "December 20, 2026\n" + "\n".join(f"Fixed thing {i}" for i in range(9)) + "\nAdded Slack thread replies and handoffs"
    assert beside("Grok Bot added Slack thread replies and handoffs", changelog, TODAY) == {date(2026, 12, 20)}


def test_a_day_must_be_on_the_page_that_is_cited() -> None:
    assert item(page_days={_same(PAGE): ["2026-12-08"]}).day is None
    assert item(page_days={_same(PAGE): ["2026-12-25"]}).day == item(page_days={_same(PAGE): []}).day == date(2026, 12, 25)


def test_one_story_from_two_pages_counts_once() -> None:
    fees = "Blinkit, Swiggy Instamart, and Zepto raised delivery and handling fees and lifted free-delivery thresholds to focus on unit economics, meaning shops can win"
    again = "Blinkit, Zepto, and Swiggy Instamart raised handling charges in a synchronised move with handling fees rising to ₹13–14, meaning the era is ending"
    rows = merge([item(fees), item(again, "2026-12-23", days={"2026-12-23"}), item(EXIT), item(fees, opened=set())])
    assert len(rows) == 2 and shortfall(rows, None, 3).endswith("I could confirm 2.")
    [note] = rows[0].more
    assert note.startswith("Also reported: Blinkit, Zepto") and "₹13–14." in note and note.endswith(f"[rival.example]({PAGE})")
    assert len(merge([item(fees), item(again, "2026-12-08")])) == 2  # weeks apart
    different = ["xAI added macOS virtual machines to Grok Build for mobile developers", "xAI announced Grok Build enterprise updates with custom roles",
                 "Jubilant shares surged nearly 20% after a supply agreement", "Bondada shares rose nearly 17% after a large order"]
    assert len(merge([item(t) for t in different])) == 4


def test_short_titles_at_the_top_are_repeats_too() -> None:
    fees = "Blinkit and Zepto raised delivery and handling fees and lifted free-delivery thresholds"
    rows = read_findings([{"text": fees, "date": "2026-12-24", "url": PAGE}])
    answer = f"### News\n1. **Fees and Free-Delivery Thresholds Hike Across Platforms (Dec 24, 2026)**\n   - **Source:** [x]({PAGE})\n   - **Meaning:** deliver free.\n\n### Advice\n1. Deliver free."
    left, rows = without_repeats(answer, rows)
    assert left == "### Advice\n1. Deliver free." and rows[0]["more"] == ["**Meaning:** deliver free."]


def test_what_was_not_found_is_no_finding() -> None:
    rows = read_findings([{"text": "The price of the Moonlight Pass could not be found.", "date": "unknown", "url": PAGE}, {"text": "Real", "date": "none", "url": PAGE}])
    answer, left = split_absent("Summary.", rows)
    assert answer == "Summary.\n\nThe price of the Moonlight Pass could not be found." and [r["text"] for r in left] == ["Real"]
    assert split_absent("I couldn’t find the pass.", rows)[0] == "I couldn’t find the pass."


@pytest.mark.asyncio
async def test_the_article_behind_a_headline_is_opened(monkeypatch) -> None:
    from datetime import datetime, timedelta, timezone

    today = datetime.now(timezone.utc).date()
    old, article = today - timedelta(days=15), "https://rival.example/swiggy-exit"
    monkeypatch.setitem(__import__("tests.unit.test_goal", fromlist=["PLAN"]).PLAN, "since", (today - timedelta(days=10)).isoformat())
    cites = finish("Here.", (EXIT, today.isoformat(), PAGE))
    w = World(LLM([act("web_search", query="a"), act("read_page", url=PAGE), cites, cites, cites, cites]))

    async def search(user_id, query, recent=None):
        from jarvis_ai.web.search import SearchResult
        return [SearchResult(title="Latest news", url=PAGE, snippet="1 day ago")]

    async def read(user_id, url):
        if url == article:
            return "Swiggy", f"Published: {old}\n{EXIT}", []
        days = "\n".join(f"Something else {i}\n{today - timedelta(days=i)}" for i in range(5))
        return "Latest news", days, [("Rs 100 crore boost for Swiggy: why exiting 10 cities helps", article)]

    w.web.search, w.web.read_with_links = search, read
    task = await w.start()
    assert any((s.arguments or {}).get("url") == article for s in task.steps)
    assert f"### Older, for background\n- **{old.day} {old:%b %Y}**: Swiggy Instamart exited" in task.result and f"]({article})" in task.result


def test_a_goal_from_an_older_version_still_works() -> None:
    from jarvis_ai.tasks.goal import upgrade

    goal = {"done_when": ["x"], "notes": ["kept"], "instead": {"a": "https://a.example"}}
    upgrade(goal)
    assert goal["lists"] == {} and goal["instead"] == {} and goal["notes"] == ["kept"] and goal["done_when"] == ["x"]


def test_advice_is_never_removed_as_a_repeat() -> None:
    rows = read_findings([{"text": "Zepto and Swiggy Instamart now take grocery orders inside AI assistants", "date": "none", "url": PAGE}])
    answer = "### 3 Things a Small Shop Should Do First\n1. **Take grocery orders like Zepto and Swiggy Instamart:** use WhatsApp.\n   - *Why*: it is quick."
    assert without_repeats(answer, rows)[0] == answer
    assert without_repeats(answer.replace("3 Things a Small Shop Should Do First", "News"), rows)[0] == ""


def test_a_name_nobody_mentions_gets_no_facts() -> None:
    name = "Zepto Moonlight Family Pass"
    answer = f"### News\nFees rose.\n\n### {name} Launch Date & Price\n- **Price:** about ₹299 a month.\n\n### Advice\nWait."
    told = admit_unseen(answer, [name])
    assert "₹299" not in told and "### Advice\nWait." in told and told.count("I couldn’t find “Zepto Moonlight Family Pass”") == 1
    assert admit_unseen("It costs ₹299.", [name]).startswith("I couldn’t find “Zepto Moonlight Family Pass”")
    assert admit_unseen(answer, []) == answer


@pytest.mark.asyncio
async def test_a_made_up_name_is_not_hunted_or_described() -> None:
    from jarvis_ai.web.search import SearchResult

    for title, unseen in (("Zepto Pass costs 299", True), ("Zepto Moonlight Family-Pass costs 299", False)):
        queries = ['"Zepto Moonlight Family Pass"', '"Zepto Moonlight" pass', "moonlight subscription zepto", "zepto moonlight offer", "Zepto news"]
        done = finish("### Zepto Moonlight Family Pass\nIt costs 299.")
        w = World(LLM([*(act("web_search", query=q) for q in queries), done, done, done]))

        async def search(user_id, query, recent=None):
            return [SearchResult(title=title, url=PAGE)]

        w.web.search = search
        task = await w.start('What does "Zepto Moonlight Family Pass" cost? Call the report "My price check".')
        asked = [s.arguments["query"] for s in task.steps if s.tool == "web_search" and s.status == "done"]
        assert (queries[3] not in asked) is unseen and queries[4] in asked
        assert ("It costs 299" not in task.result) is unseen and ("I couldn’t find “Zepto" in task.result) is unseen
        assert "My price check" not in task.result


def test_unlinked_items_at_the_top_are_repeats_by_their_first_point() -> None:
    rows = read_findings([{"text": "Blinkit reported positive adjusted EBITDA while Instamart and Zepto continued to face losses", "date": "none", "url": PAGE}])
    answer = (
        "### News\n1. **Blinkit Reaches Profitability Milestone** (2026-12-15)\n"
        "   - *Details:* Blinkit posted a positive adjusted EBITDA while Zepto and Instamart continued facing pressures.\n   - *Meaning:* compete on service."
    )
    left, rows = without_repeats(answer, rows)
    assert left == "" and rows[0]["more"] == ["*Meaning:* compete on service."]
