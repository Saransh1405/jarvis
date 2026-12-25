"""What counts as new, old or unconfirmed is decided in code, from what was really read."""

import json
from datetime import date

import pytest

from jarvis_ai.tasks.goal import _same, _split, new_goal
from jarvis_ai.tasks.planner import parse_plan
from jarvis_ai.tasks.report import judge, read_findings, render, strange_numbers, with_days, without_repeats
from jarvis_ai.tools.registry import build_default_registry
from jarvis_ai.web.dates import find_dates, published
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
    assert without_repeats(answer, rows) == "### Brief\n\n#### Summary\nMarkets fell.\n\n#### Risks\n- Oil is expensive and could stay so."
    assert without_repeats(answer, []) == answer
    told = render("", [item("On December 25, 2026, Yes Bank rose")], None)
    assert "**25 Dec 2026**: Yes Bank rose" in told


def test_lines_left_in_the_answer_are_renumbered_and_dated() -> None:
    rows = read_findings([{"text": "Alpha wins a big rail order in Gujarat", "date": "none", "url": PAGE}])
    answer = f"1. Alpha wins a big rail order\n2. **Beta** [slips]({PAGE}) after results\n3. Gamma\n\nMore\n\n1. Delta"
    assert without_repeats(answer, rows) == f"1. **Beta** [slips]({PAGE}) after results\n2. Gamma\n\nMore\n\n1. Delta"
    line = f"Beta [slips]({PAGE})"
    assert with_days(line, TODAY, lambda url: "2026-12-08") == f"{line} (8 Dec 2026)"
    assert with_days(line, TODAY, lambda url: "") == f"{line} (date unknown)"
    assert with_days(line, None, lambda url: "") == line and with_days("No link", TODAY, lambda url: "") == "No link"


def test_plans_and_written_answers() -> None:
    plan = parse_plan(json.dumps({"done_when": ["x"], "since": "2026-12-24"}), build_default_registry())
    assert plan.since == "2026-12-24" and new_goal(["x"], 10, None, "soon")["since"] == ""
    assert _split('```json\n{"result": "Hi", "findings": [{"text": "a"}]}\n```') == ("Hi", [{"text": "a", "date": "unknown", "url": ""}])
    assert _split("Just words {") == ("Just words {", [])
    assert USER
