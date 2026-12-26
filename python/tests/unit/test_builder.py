"""Describe a job, get a checked setup, and create the bot from it."""

import json
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient
from test_bots import LLM
from test_skills import SkillWorld

from jarvis_ai.api.main import app
from jarvis_ai.billing.plans import PlanLimitError
from jarvis_ai.builder import Can, DraftError, build, draft_bot, what_it_can
from jarvis_ai.builder.draft import read_draft
from jarvis_ai.skills import SkillError

MARKET = {
    "name": "Market Brief",
    "job": "You follow the Indian stock market. Always give a source.",
    "needs": ["web"],
    "routines": [
        {"name": "Morning brief", "instructions": "Report the 5 things that matter most today.", "days": ["mon", "tue", "wed", "thu", "fri"],
         "time": "9:30", "holidays": "NSE stock market"}
    ],
    "limits": [],
    "daily_limit_inr": None,
}


def read(data, said="", can=Can(), may_ask=True):
    return read_draft(json.dumps(data), said, can, may_ask=may_ask)


class Replies(LLM):
    def __init__(self, *replies) -> None:
        super().__init__()
        self.replies, self.prompts = [r if isinstance(r, str) else json.dumps(r) for r in replies], []

    async def complete(self, prompt, *, system=None):
        self.prompts.append(prompt)
        self.systems.append(system or "")
        return self.replies.pop(0)


def test_a_good_setup_is_read() -> None:
    d = read(MARKET)
    [r] = d.routines
    assert (d.name, r.days, r.time, r.holidays) == ("Market Brief", [0, 1, 2, 3, 4], "09:30", "NSE stock market")
    assert (d.daily_limit_inr, d.run_limit_inr, d.setup) == (50, 10, [])


def test_only_what_the_job_needs_is_open_and_nothing_is_always_allowed() -> None:
    d = read(MARKET)
    assert set(d.rules) == {"send_email", "read_email", "add_events", "read_calendar", "browser", "browser_submit"}
    assert set(d.rules.values()) == {"never"}
    booking = read(MARKET | {"needs": ["browser_submit", "send_email", "made_up"], "rules": {"send_email": "allow"}})
    assert not {"browser", "browser_submit", "send_email"} & set(booking.rules)
    assert set(booking.rules.values()) == {"never"}


def test_the_user_is_told_what_is_missing() -> None:
    can = Can(missing={"read_email": "Connect Gmail in Apps first.", "send_email": "Connect Gmail in Apps first."}, routines_full="Full.")
    assert read(MARKET | {"needs": ["read_email", "send_email"]}, can=can).setup == ["Connect Gmail in Apps first.", "Full."]
    assert read(MARKET | {"needs": [], "routines": []}, can=can).setup == []


def test_a_spending_limit_must_come_from_the_user() -> None:
    capped = MARKET | {"daily_limit_inr": 5}
    assert read(capped, "spend at most 5 rupees a day").daily_limit_inr == 5
    assert read(capped, "spend at most 5 rupees a day").run_limit_inr == 5
    assert read(capped, "find 50 stocks").daily_limit_inr == 50
    assert read(MARKET | {"daily_limit_inr": 1500}, "up to ₹1,500").daily_limit_inr == 1500


def test_apps_it_cannot_connect_to_are_always_named() -> None:
    assert read(MARKET, "review every pull request").limits[0].startswith("It can’t connect to GitHub yet.")
    assert "Instagram or X" in read(MARKET, "post to instagram and on X").limits[0]
    for fine in ("cut me some slack", "a notion of time", "find x in my homework", "iPhone X price"):
        assert read(MARKET, fine).limits == []
    told = MARKET | {"limits": ["It can't access GitHub.", "It checks once a day.", "It can't track spending limits."]}
    assert read(told, "watch my github").limits[1:] == ["It checks once a day."]
    assert read(told, "spend 20 a day").limits == told["limits"][:2]
    assert read(MARKET | {"needs": ["browser"]}, "open linkedin for me").limits == []


def test_odd_schedules_and_names_are_tidied() -> None:
    routine = {"name": "Check", "instructions": "Look."}
    d = read(MARKET | {"routines": [
        routine | {"time": "18:00"}, routine | {"days": ["Monday", "someday"], "time": "25:99"}, routine, routine]})
    assert [(r.name, len(r.days), r.time) for r in d.routines] == [("Check", 7, "18:00"), ("Check 2", 1, "09:00"), ("Check 3", 0, "")]
    long = read(MARKET | {"job": "You help. " + "Never email anyone about it. " * 30})
    assert len(long.job) <= 500 and long.job.endswith("it.")


@pytest.mark.parametrize(
    ("said", "kept"),
    [
        ("You check email every Monday morning for bills. Never reply.", "You check email for bills. Never reply."),
        ("You report the market every weekday at 9:30 AM.", "You report the market."),
        ("You report the market every weekday at 9:30 AM UTC. Be brief.", "You report the market. Be brief."),
        ("You give cricket news every day at 8am and 8pm, briefly.", "You give cricket news, briefly."),
        ("You report news. Every day, gather five items.", "You report news. Every day, gather five items."),
        ("You write a meal plan for every day of the week.", "You write a meal plan for every day of the week."),
    ],
)
def test_the_schedule_is_not_repeated_in_the_job(said, kept) -> None:
    assert read(MARKET | {"job": said}).job == kept
    assert read(MARKET | {"job": said, "routines": []}).job == said  # nothing else says when


@pytest.mark.parametrize("bad", ["", "no json", "[1]", '{"name": "x"}', '{"job": "x", "name": ""}', '{"questions": "what?"}'])
def test_unusable_replies_are_refused(bad) -> None:
    assert read_draft(bad, "", Can(), may_ask=True) is None


@pytest.mark.asyncio
async def test_it_asks_once_then_must_decide() -> None:
    llm = Replies({"questions": ["Which company?"]}, {"questions": ["And which city?"]}, MARKET)
    assert (await draft_bot(llm, "watch my rival", [], Can())).questions == ["Which company?"]
    made = await draft_bot(llm, "watch my rival", [("Which company?", "Acme"), ("Where?", "")], Can())
    assert made.name == "Market Brief"  # the second round of questions was refused and tried again
    assert len(made.setup) == 1 and made.setup[0].endswith("Where?")
    assert "The user said: Acme" in llm.prompts[-1] and "(no answer)" in llm.prompts[-1]
    with pytest.raises(DraftError):
        await draft_bot(Replies("?", "?"), "x", [], Can())


@pytest.mark.asyncio
async def test_a_refusal_gets_a_second_look() -> None:
    no = {"cannot": "I can't watch it all day.", "instead": "Check once a day"}
    llm = Replies(no, MARKET)
    assert (await draft_bot(llm, "watch the market", [], Can())).name == "Market Brief"
    assert "all day" in llm.prompts[1] and "all day" not in llm.prompts[0]
    assert (await draft_bot(Replies(no, no), "x", [], Can())).instead == "Check once a day"
    assert (await draft_bot(Replies(no, "?"), "x", [], Can())).cannot == no["cannot"]


@pytest.mark.asyncio
async def test_what_it_can_is_looked_up() -> None:
    async def status(_user):
        return {"status": "active", "gmail": True, "gmail_send": False, "calendar": False}

    async def no(_user):
        return False

    async def full(_user, _active):
        raise PlanLimitError("The Free plan runs up to 2 routines at a time.")

    async def none(_user):
        return []

    can = await what_it_can("u", google=SimpleNamespace(status=status), browsers=SimpleNamespace(enabled=no), web=object(),
                            billing=SimpleNamespace(check_routines=full), skills=SimpleNamespace(list=none))
    assert "read_email" not in can.missing and "web" not in can.missing
    assert "Connect Gmail" in can.missing["send_email"] and "Pro" in can.missing["browser"]
    assert "2 routines" in can.routines_full
    assert "web" in (await what_it_can("u")).missing


FIELDS = {"name": "Market Brief", "job": "Follow it", "color": "#6a4ce2", "daily_limit_inr": 50}
ROUTINE = {"name": "Brief", "instructions": "Report", "days": [0, 1], "at_time": "09:30", "skip": ["2027-01-26 Republic Day"]}


@pytest.mark.asyncio
async def test_routines_start_off_and_turn_on_later() -> None:
    w = SkillWorld(limits=True)
    for _ in range(2):  # the Free plan's two are in use
        await w.routine(name=f"r{_}")
    bot = await build(w.bots, w.skills, "u", rules={"send_email": "never"}, routines=[ROUTINE], **FIELDS)
    assert next(r for r in bot["rules"] if r["id"] == "send_email")["choice"] == "never"
    [skill] = await w.skills.for_bot("u", bot["id"])
    assert (skill.paused, skill.next_run_at, skill.skip) == (True, None, ROUTINE["skip"])
    with pytest.raises(PlanLimitError):
        await w.skills.update("u", skill.id, paused=False)
    w.billing._limits_on = False
    on = await w.skills.update("u", skill.id, paused=False)
    assert on.next_run_at and not on.paused


@pytest.mark.asyncio
async def test_a_failure_leaves_nothing_behind() -> None:
    w = SkillWorld()
    with pytest.raises(SkillError):
        await build(w.bots, w.skills, "u", rules={}, routines=[ROUTINE, ROUTINE], **FIELDS)
    with pytest.raises(ValueError):
        await build(w.bots, w.skills, "u", rules={"browser_submit": "allow"}, routines=[], **FIELDS)
    assert [b.is_main for b in await w.store.list("u")] == [True]
    assert await w.skill_store.list("u") == []


def test_the_api() -> None:
    me = {"X-User-ID": "builder-user"}
    with TestClient(app) as client:
        ask = {"description": "Every weekday at 9:30 tell me what matters in the market"}
        assert client.post("/api/v1/bots/draft", json=ask).status_code == 401
        assert client.post("/api/v1/bots/draft", json={"description": " "}, headers=me).status_code == 422

        state = app.state
        state.orchestrator.llm.complete = Replies("nope", "nope", MARKET, {"questions": ["Which one?"]}, *[{"cannot": "No.", "instead": "Try"}] * 2).complete

        def used():
            return client.get("/api/v1/billing", headers=me).json()["today"]["messages"]["used"]

        failed = client.post("/api/v1/bots/draft", json=ask, headers=me)
        assert failed.status_code == 502 and "by hand" in failed.json()["detail"] and used() == 0
        made = client.post("/api/v1/bots/draft", json=ask, headers=me).json()["bot"]
        assert used() == 1 and made["routines"][0]["schedule"] == {"days": [0, 1, 2, 3, 4], "time": "09:30", "skip": []}
        assert client.post("/api/v1/bots/draft", json=ask, headers=me).json()["questions"] == ["Which one?"]
        assert client.post("/api/v1/bots/draft", json=ask, headers=me).json()["instead"] == "Try"
        assert len(client.get("/api/v1/bots", headers=me).json()) == 1  # drafting saves nothing

        body = {k: made[k] for k in ("name", "job", "daily_limit_inr", "run_limit_inr", "routines")}
        body["rules"] = {r["id"]: r["choice"] for r in made["rules"]}
        built = client.post("/api/v1/bots/build", json=body, headers=me)
        assert built.status_code == 201, built.text
        assert built.json()["rules"] == made["rules"]
        [skill] = client.get("/api/v1/skills", headers=me).json()
        assert (skill["bot_id"], skill["paused"], skill["next_run_at"]) == (built.json()["id"], True, None)
        twice = body | {"routines": body["routines"] * 2}
        assert client.post("/api/v1/bots/build", json=twice, headers=me).status_code == 409
        assert client.post("/api/v1/bots/build", json=body | {"rules": {"forget_all": "allow"}}, headers=me).status_code == 422
        assert client.post("/api/v1/bots/build", json=body | {"routines": body["routines"] * 4}, headers=me).status_code == 422
        assert len(client.get("/api/v1/bots", headers=me).json()) == 2
