"""Prices of the user's own country, and addresses a model copied wrong."""

import pytest

from jarvis_ai.tasks.goal import mend_links, new_goal
from jarvis_ai.tasks.money import foreign, home, mark_foreign
from tests.unit.test_facts import Hosts
from tests.unit.test_goal import LLM, act, finish

ASK = "Compare Google Workspace and Zoho Mail for a company in India: price per user, with links."
GOOGLE, ZOHO = "https://workspace.google.com/pricing", "https://www.zoho.com/mail/pricing"
TVS = "https://news.example/latest/photo/212km-range-space-for-two-helmets-meet-tvs-feature-packed-electric-scooter-575364-2026-12-23"


def test_whose_prices() -> None:
    assert home(ASK, "Europe/Berlin") == ("₹", "India") and home("Cheapest mail plan?", "Asia/Kolkata") == ("₹", "India")
    assert home("Hotels for a trip to Paris", "Asia/Kolkata") == home("Compare prices in India and the UK", "Asia/Kolkata") == ("", "")
    assert home("Tell us which phone to buy", "UTC") == ("", "")
    assert foreign("€6.80 per user", "₹") and foreign("Costs $24", "₹") and foreign("24 dollars", "₹")
    assert not foreign("$24 (about ₹2,000)", "₹") and not foreign("30 GB", "₹") and not foreign("€6.80", "") and not foreign("Rs 59", "₹")
    assert mark_foreign("- Price: €6.80\n- 30 GB", "₹") == "- Price: €6.80 (not in ₹, so this may be another country’s price and plan)\n- 30 GB"


def world(*drafts):
    plan = {"title": "Mail", "done_when": ["Price of each"], "subjects": ["Google Workspace", "Zoho Mail"]}
    pages = {GOOGLE: "Google Workspace Starter costs €6.80 and in India ₹270", ZOHO: "Zoho Mail Lite costs ₹59"}
    return Hosts(LLM([act("web_search", query="Google Workspace"), act("read_page", url=GOOGLE), act("read_page", url=ZOHO), *drafts]), pages, plan)


@pytest.mark.asyncio
async def test_a_foreign_price_is_sent_back_then_marked() -> None:
    abroad = finish(f"### Google Workspace\n- Price: €6.80 [page]({GOOGLE})\n\n### Zoho Mail\n- Price: ₹59 [page]({ZOHO})")
    at_home = finish(f"### Google Workspace\n- Price: ₹270 [page]({GOOGLE})\n\n### Zoho Mail\n- Price: ₹59 [page]({ZOHO})")
    w = world(abroad, at_home)
    task = await w.start(ASK)
    assert "The user wants prices for India, in ₹" in w.llm.seen[0]
    assert "These prices are not in ₹: Price: €6.80" in w.llm.seen[4] and "₹270" in task.result and "another country" not in task.result
    task = await world(abroad).start(ASK)
    assert task.result.count("may be another country’s price and plan") == 1


def test_miscopied_addresses_are_mended() -> None:
    goal = new_goal(["x"], 10)
    goal["found"] = [TVS, "https://news.example/latest/photo/other-story-1"]
    goal["urls"] = [*goal["found"], "https://news.example/link-on-a-page"]
    assert mend_links(f"[a]({TVS.replace('575364', '57364')}).", goal) == f"[a]({TVS})."
    assert mend_links(TVS[:75] + "…", goal) == TVS
    for same in (TVS, "https://news.example/link-on-a-page", "https://news.example/invented", TVS.replace("news.example", "evil.example")):
        assert mend_links(same, goal) == same
    goal["found"].append(TVS.replace("575364", "575365"))
    assert mend_links(TVS.replace("575364", "575366"), goal) == TVS.replace("575364", "575366")  # it could be either
