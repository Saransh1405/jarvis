"""Routines that start when GitHub tells our app about something."""

import hashlib
import hmac
import json
import os
from datetime import datetime, timedelta, timezone
from uuid import uuid4

import httpx
import pytest
from fastapi.testclient import TestClient
from test_bots import LLM
from test_builder import MARKET, read
from test_skills import SkillWorld

from jarvis_ai.api.main import app
from jarvis_ai.apps.catalog import APPS, GITHUB
from jarvis_ai.apps.service import AppError, AppLogin, AppsService
from jarvis_ai.apps.store import AppConnection, AppsRepository, InMemoryAppsStore
from jarvis_ai.builder.draft import Can, system_for
from jarvis_ai.skills import SkillError
from jarvis_ai.skills.store import SkillsRepository
from jarvis_ai.tasks.routes import task_out
from jarvis_ai.triggers import TriggerError, describe, tidy
from jarvis_ai.triggers.github import read_delivery, repo_name, signed
from jarvis_ai.triggers.watcher import TriggerWatcher

SECRET, KEY = "a-webhook-secret", "MDEyMzQ1Njc4OTAxMjM0NTY3ODkwMTIzNDU2Nzg5MDE="
PLAN = '{"title": "x", "steps": [{"name": "Tell the user"}]}'
OURS = {"client_id": "id", "slug": "jarvis"}


def on(watch="pull", **more) -> dict:
    return {"kind": "github", "watch": watch, "repo": "", "branch": "", "words": [], **more}


def sign(body: bytes, secret=SECRET) -> str:
    return "sha256=" + hmac.new(secret.encode(), body, hashlib.sha256).hexdigest()


def told(kind="pull_request", action="opened", *, by="asha", repo="acme/web", installation=1, number=12, title="Fix login", type="User", **more) -> dict:
    user = {"login": by, "type": type}
    thing = {"id": number * 100, "number": number, "title": title, "user": user, "html_url": f"https://github.com/{repo}/pull/{number}", "body": "The button was hidden.",
             "updated_at": "2026-12-28T10:00:00Z", "labels": [{"name": "bug"}]}
    pull = {**thing, "draft": False, "head": {"ref": "fix"}, "base": {"ref": "main"}}
    base = {"action": action, "sender": user, "repository": {"id": 5, "full_name": repo}, "installation": {"id": installation}}
    part = {"pull_request": {"pull_request": pull}, "pull_request_review": {"pull_request": pull}, "pull_request_review_comment": {"pull_request": pull},
            "issues": {"issue": thing}, "issue_comment": {"issue": thing}, "check_suite": {}}[kind]
    for name, value in more.items():
        part[name] = {**part.get(name, {}), **value} if isinstance(value, dict) else value
    return base | part


def suite(conclusion="failure", branch="main", id=7, **more) -> dict:
    return told("check_suite", "completed", check_suite={"id": id, "conclusion": conclusion, "head_branch": branch, "head_sha": "abc", "updated_at": "t1", "app": {"name": "GitHub Actions"},
                "head_commit": {"message": "Add search\n\nlong", "author": {"name": "Asha"}}, "pull_requests": [{"number": 12}], **more})


class Hub(AppsService):
    """Everything but the network."""

    def __init__(self) -> None:
        super().__init__(InMemoryAppsStore(), {"github": AppLogin("id", "secret", "https://x.example", "jarvis", SECRET)}, encryption_key=KEY)
        for user, login in (("u", "me"), ("v", "vik")):
            self._store.connections[user, "github"] = AppConnection(user, "github", login, "")
        self.installed = {"u": [1], "v": [2]}
        self.repos = {"u": {"acme/web", "acme/api"}, "v": {"vik/shop"}}
        self.every, self.found, self.calls, self.down = "all", [], [], ""

    async def api(self, user_id, one, path, params=None):
        self.calls.append(path)
        if self.down:
            raise AppError(self.down)
        if path == "/user/installations":
            return 200, {"installations": [{"id": i, "account": {"login": "acme" if i == 1 else "vik"}, "repository_selection": self.every} for i in self.installed[user_id]]}
        if path.startswith("/user/installations/"):
            return 200, {"repositories": [{"full_name": r} for r in self.repos[user_id] if r != "acme/api"]}
        if path == "/search/issues":
            self.asked = params["q"]
            return 200, {"items": self.found}
        if path.endswith("/check-runs"):
            return 200, {"check_runs": [{"name": "unit tests", "conclusion": "failure", "output": {"title": "2 failed", "summary": "test_login"}}, {"name": "lint", "conclusion": "success"}]}
        name = path.removeprefix("/repos/").lower()
        return (200, {"full_name": "acme/web" if name == "acme/old" else name}) if name in self.repos[user_id] | {"acme/old"} else (404, {})


class HubWorld(SkillWorld):
    def __init__(self) -> None:
        super().__init__(LLM(plan=PLAN))
        self.clock = timedelta(0)
        self.hub, self.source = Hub(), self.skills.sources["github"]
        self.source._apps = self.hub
        self.watcher = TriggerWatcher(self.skill_store, skills=self.skills, bots=self.bots, sources=self.skills.sources)

    async def watch(self, trigger=None, user="u", **more):
        return await self.skills.create(user, more.pop("bot_id", None), name=more.pop("name", "Watch"), instructions="Sum it up", trigger=trigger or on(), **more)

    async def say(self, data, kind="pull_request") -> bool:
        body = json.dumps(data).encode()
        return await self.source.received(kind, body, sign(body))

    async def look(self, user="u") -> list[str]:
        """The titles of what started. What was told is made a little older first, as if the look came later."""
        store = self.skill_store
        store._github = {k: type(x)(**{**vars(x), "at": x.at - timedelta(seconds=11)}) for k, x in store._github.items()}
        for s in list(store._skills.values()):
            await store.update(s.id, trigger_from=s.trigger_from and s.trigger_from - timedelta(seconds=11))
        before = len(await self.tasks.list(user))
        self.clock += timedelta(minutes=2)
        await self.watcher.check_due(datetime.now(timezone.utc) + self.clock)
        await self.dispatch.drain()
        tasks = await self.tasks.list(user)
        return [t.title for t in tasks[: len(tasks) - before]]


@pytest.fixture
def w() -> HubWorld:
    return HubWorld()


def test_what_to_watch() -> None:
    made = tidy({"kind": "github", "watch": "pull", "repo": " https://github.com/acme/web/pulls?q=1 ", "branch": "x", "words": ["bug", "bug", ""]})
    assert made == on(repo="acme/web", words=["bug"]) and tidy(made) == made
    assert describe(made) == "when a pull request is opened on GitHub with “bug” in the title, in acme/web"
    assert describe(tidy(on("failed", branch="main", words=["x"]))) == "when checks fail on GitHub on the branch main"
    for name, right in (("acme/web.js", "acme/web.js"), ("github.com/a/b.git", "a/b"), ("acme", ""), ("a/..", ""), ("a b/c", ""), ("https://evil.example/a/b", ""), ("acme/web/../../user", "acme/web")):
        assert repo_name(name) == right, name
    for bad in (on("gone"), on(repo="just words"), on(words=[str(n) for n in range(11)])):
        with pytest.raises(TriggerError):
            tidy(bad)


def test_only_github_can_sign() -> None:
    assert signed(SECRET, b"x", sign(b"x"))
    for secret, body, signature in ((SECRET, b"y", sign(b"x")), (SECRET, b"x", sign(b"x", "other")), (SECRET, b"x", ""), (SECRET, b"x", "sha256=é"), ("", b"x", sign(b"x", ""))):
        assert not signed(secret, body, signature)


@pytest.mark.parametrize(("kind", "data", "key", "shown"), [
    ("pull_request", told(), "pull:1200", "Branch: fix into main"),
    ("pull_request", told(action="ready_for_review"), "pull:1200", "number 12"),
    ("pull_request", told(pull_request={"draft": True}), None, ""),
    ("pull_request", told(action="synchronize"), None, ""),
    ("pull_request", told(action="review_requested", requested_reviewer={"login": "me"}), "review_asked:1200:me:2026-12-28T10:00:00Z", "asked to review"),
    ("pull_request", told(action="review_requested", requested_team={"name": "devs"}), None, ""),
    ("issues", told("issues"), "issue:1200", "Issue: #12 Fix login"),
    ("issues", told("issues", "assigned", assignee={"login": "me"}), "assigned:1200:me:2026-12-28T10:00:00Z", "assigned to the user"),
    ("issues", told("issues", "closed"), None, ""),
    ("pull_request_review", told("pull_request_review", "submitted", review={"id": 1, "state": "changes_requested", "body": "No"}), "review:1", "Verdict: changes requested"),
    ("pull_request_review", told("pull_request_review", "submitted", review={"id": 1, "state": "commented", "body": None}), None, ""),
    ("pull_request_review", told("pull_request_review", "submitted", type="Bot", review={"id": 1, "state": "approved"}), None, ""),
    ("issue_comment", told("issue_comment", "created", comment={"id": 3, "body": "Why?"}), "comment:issue_comment:3", "Comment: Why?"),
    ("issue_comment", told("issue_comment", "edited", comment={"id": 3, "body": "Why?"}), None, ""),
    ("issue_comment", told("issue_comment", "created", type="Bot", comment={"id": 3, "body": "Why?"}), None, ""),
    ("pull_request_review_comment", told("pull_request_review_comment", "created", comment={"id": 3, "body": "Why?", "path": "a.py", "line": 4}), "comment:pull_request_review_comment:3", "a.py, line 4"),
    ("check_suite", suite(), "failed:7:t1", "Commit message: Add search"),
    ("check_suite", suite("success"), None, ""),
    ("check_suite", suite("cancelled"), None, ""),
    ("ping", {"zen": "x", "hook_id": 1}, None, ""),
    ("pull_request", {**told(), "installation": None}, None, ""),
    ("pull_request", [], None, ""),
])
def test_reading_what_github_says(kind, data, key, shown) -> None:
    one = read_delivery(kind, data)
    assert (one and one.key) == key and (one is None or shown in one.event.text)


def test_odd_text_can_be_stored() -> None:
    one = read_delivery("pull_request", told(title="a\x00b\ud800", pull_request={"body": "x" * 90_000}))
    assert "\\u0000" not in json.dumps([one.facts, one.event.title, one.event.text]) and "\\ud8" not in json.dumps([one.facts, one.event.title]) and len(one.event.text) < 14_000


@pytest.mark.asyncio
async def test_a_pull_request_starts_it_once(w) -> None:
    skill = await w.watch(on(repo="Acme/Web", words=["login"]))
    calls = len(w.hub.calls)
    assert await w.look() == [] and len(w.hub.calls) == calls  # nothing told, so nothing is asked
    assert await w.say(told()) and await w.say(told()) and await w.say(told(action="ready_for_review"))
    assert await w.say(told(number=13, title="Something else"))
    assert not await w.say(told(number=14, repo="acme/api")) and not await w.say(told("issues"), "issues")  # nobody watches those, so they aren't kept
    assert await w.look() == ["Watch: #12 Fix login"] and await w.look() == []
    [task] = await w.tasks.list("u")
    assert "owner acme, repo web, number 12" in task.input and "The button was hidden." in task_out(task).input
    assert (await w.one(skill)).last_error is None


@pytest.mark.asyncio
async def test_what_has_just_come_in_waits_a_moment(w) -> None:
    await w.watch()
    await w.say(told())
    await w.watcher.check_due(datetime.now(timezone.utc))
    assert await w.tasks.list("u") == [] and await w.look() == ["Watch: #12 Fix login"]


@pytest.mark.asyncio
async def test_nobody_is_told_what_they_may_not_see(w) -> None:
    await w.watch(name="Mine")
    await w.watch(user="v", name="Theirs")
    await w.say(told())  # in acme, where only u is
    await w.say(told(number=13, title="Secret", repo="acme/private"))  # u is in acme, but not in this one
    assert await w.look("v") == []
    assert [t.title for t in await w.tasks.list("u")] == ["Mine: #12 Fix login"]
    with pytest.raises(SkillError, match="can’t see acme/web on GitHub"):
        await w.watch(on(repo="acme/web"), user="v", name="Sneaky")
    w.hub.installed["u"] = []  # taken off the organisation
    await w.say(told(number=15))
    assert await w.look() == []


@pytest.mark.asyncio
async def test_only_what_is_for_the_user(w) -> None:
    await w.watch(on("review_asked"), name="Reviews")
    await w.watch(on("assigned"), name="Issues")
    for who in ("vik", "Me"):
        await w.say(told(action="review_requested", requested_reviewer={"login": who}))
        await w.say(told("issues", "assigned", assignee={"login": who}, title=f"For {who}"), "issues")
    assert sorted(await w.look()) == ["Issues: #12 For Me", "Reviews: #12 Fix login"]


@pytest.mark.asyncio
async def test_failed_checks_say_which(w) -> None:
    await w.watch(on("failed", branch="main"))
    await w.say(suite(branch="other", id=8), "check_suite")
    await w.say(suite(), "check_suite")
    assert await w.look() == ["Watch: Checks failed on main: Add search"]
    [task] = await w.tasks.list("u")
    assert "unit tests" in task.input and "2 failed" in task.input and "lint" not in task.input


@pytest.mark.asyncio
async def test_what_jarvis_posts_starts_nothing(w) -> None:
    await w.watch(on("comment"), name="Comments")
    await w.watch(on("review"), name="Answers")
    tools = {t.name: t for t in GITHUB.tools}

    async def call(*_):
        return "posted"

    w.hub._call = call
    assert not await w.say(told("issue_comment", "created", comment={"id": 1, "body": "x", "performed_via_github_app": OURS}), "issue_comment")
    # GitHub doesn't say so for reviews, so we remember them. Another user's Jarvis counts too.
    w.hub._store.connections["v", "github"] = AppConnection("v", "github", "Vik", "")
    await w.hub.use("v", GITHUB, tools["github_review"], {"owner": "Acme", "repo": "web", "number": 12, "verdict": "COMMENT", "body": "x"})
    for id, by in ((2, "vik"), (3, "asha")):
        await w.say(told("pull_request_review", "submitted", by=by, review={"id": id, "state": "commented", "body": f"by {by}"}), "pull_request_review")
    assert await w.look() == ["Answers: #12 Fix login"]
    assert "by asha" in (await w.tasks.list("u"))[0].input
    assert await w.hub._numbered("u", GITHUB, '{"url": "https://github.com/a/b/issues/9"}', {"owner": "a", "repo": "b"}) == ["a/b#9@me"]


@pytest.mark.asyncio
async def test_turning_it_on(w) -> None:
    with pytest.raises(SkillError, match="can’t see acme/gone on GitHub"):
        await w.watch(on(repo="acme/gone"))
    with pytest.raises(SkillError, match="acme/old is now called acme/web"):
        await w.watch(on(repo="acme/old"))
    w.hub.every = "selected"
    assert await w.watch(on(repo="acme/web"))
    with pytest.raises(SkillError, match="doesn’t tell Jarvis about acme/api yet. Press Choose repositories"):
        await w.watch(on(repo="acme/api"), name="Other")
    w.hub.installed["u"] = []
    with pytest.raises(SkillError, match="hasn’t been given any"):
        await w.watch(name="Any")
    w.hub._logins = {"github": AppLogin("id", "secret", "https://x.example")}
    with pytest.raises(SkillError, match="can’t start routines on this server yet"):
        await w.watch(name="Any")
    bot = await w.bot()
    with pytest.raises(SkillError, match="isn’t allowed to see your GitHub"):
        await w.watch(bot_id=bot)


@pytest.mark.asyncio
async def test_losing_the_connection(w) -> None:
    skill = await w.watch()
    w.hub.down = "GitHub had a problem."
    await w.say(told())
    assert await w.look() == [] and (await w.one(skill)).last_error is None
    w.hub.down = ""
    assert await w.look() == ["Watch: #12 Fix login"]
    conn = w.hub._store.connections.pop(("u", "github"))
    await w.look()
    assert "Connect it in Apps. Then this routine carries on" in (await w.one(skill)).last_error
    w.hub._store.connections["u", "github"] = conn


@pytest.mark.asyncio
async def test_trying_it(w) -> None:
    skill = await w.watch(on("comment"), paused=True)
    with pytest.raises(SkillError, match="hasn’t told Jarvis about one of these yet"):
        await w.skills.run("u", skill.id)
    await w.say(told("issue_comment", "created", comment={"id": 3, "body": "Why?"}), "issue_comment")
    assert await w.look() == []
    assert "Comment: Why?" in (await w.skills.run("u", skill.id)).input
    fresh = await w.watch(on("review_asked"), name="Reviews", paused=True)
    with pytest.raises(SkillError, match="No GitHub event like that"):
        await w.skills.run("u", fresh.id)
    w.hub.found = [{"number": 4, "title": "Old one", "repository_url": "https://api.github.com/repos/acme/web", "body": "Hi"}]
    task = await w.skills.run("u", fresh.id)
    assert task.title == "Reviews: #4 Old one" and "trying this out" in task.input and "review-requested:me" in w.hub.asked and "user:acme" in w.hub.asked


@pytest.mark.asyncio
async def test_asking_github_itself() -> None:
    seen = []

    def answer(request):
        seen.append(request)
        path = request.url.path
        if path == "/limit":
            return httpx.Response(403, headers={"x-ratelimit-remaining": "0"})
        return httpx.Response({"/old": 401, "/gone": 404, "/down": 502}.get(path, 200), json={"ok": 1})

    apps = AppsService(InMemoryAppsStore(), {"github": AppLogin("id", "s", "x")}, encryption_key=KEY, http=httpx.AsyncClient(transport=httpx.MockTransport(answer)))
    await apps._store.save(AppConnection("u", "github", "me", apps._lock_away({"access": "tok", "until": None})))
    assert await apps.api("u", GITHUB, "/x", {"q": "a b"}) == (200, {"ok": 1}) and (await apps.api("u", GITHUB, "/gone"))[0] == 404
    assert seen[0].headers["authorization"] == "Bearer tok" and seen[0].url.host == "api.github.com" and seen[0].url.params["q"] == "a b"
    for path, words in (("/limit", "limiting requests"), ("/down", "had a problem"), ("/old", "access has ended")):
        with pytest.raises(AppError, match=words):
            await apps.api("u", GITHUB, path)


def test_the_address() -> None:
    with TestClient(app) as client:
        source = client.app.state.skills.sources["github"]
        kept, source._apps = source._apps, Hub()
        try:
            def post(body, signature):
                return client.post("/api/v1/apps/github/webhook", content=body, headers={"X-GitHub-Event": "pull_request", "X-Hub-Signature-256": signature}).status_code

            assert [post(b, s) for b, s in ((b"{}", sign(b"{}")), (b"{}", ""), (b"{}", sign(b"{} ")), (b"{", sign(b"{")), (b"\xff", sign(b"\xff")))] == [202, 401, 401, 400, 400]
            source._apps = None
            assert post(b"{}", sign(b"{}")) == 401
        finally:
            source._apps = kept
        assert client.post("/api/v1/skills", headers={"X-User-ID": "u"}, json={"name": "x", "instructions": "x", "trigger": on("gone")}).status_code == 422


def test_the_builder_can_choose_it() -> None:
    routine = {"name": "Review", "instructions": "Read the pull request's diff", "days": [], "time": "", "email": {"from": []}, "page": None, "webhook": False}

    def made(said, **more):
        return read(MARKET | {"needs": [], "routines": [routine | {"github": more}]}, said=said, can=Can(apps=APPS))

    d = made("review every pull request in acme/web", watch="pull", repo="acme/web", words=[])
    assert d.routines[0].trigger == on(repo="acme/web") and d.rules["github_read"] == "allow"
    assert made("tell me when tests fail", watch="failed", repo="made/up", branch="main").routines[0].trigger == on("failed")
    assert '"github": null' in system_for(APPS) and "something happens on GitHub" not in system_for(())


@pytest.mark.asyncio
async def test_in_postgres() -> None:
    if not (url := os.environ.get("JARVIS_TEST_DATABASE_URL")):
        pytest.skip("needs JARVIS_TEST_DATABASE_URL")
    from jarvis_ai.db import create_pool, run_migrations

    pool = await create_pool(url)
    try:
        await run_migrations(pool)
        store, apps, user, n = SkillsRepository(pool), AppsRepository(pool), f"hub-{uuid4()}", uuid4().int % 10**9
        long_ago, soon = datetime.now(timezone.utc) - timedelta(minutes=5), datetime.now(timezone.utc) + timedelta(minutes=5)
        repo = f"acme/r{n}"
        one = read_delivery("pull_request", told(number=n, repo=repo, installation=n))
        skill = await store.create(user, None, name="x", instructions="x", trigger=on(repo=repo.upper()), paused=True)
        assert await store.add_github(one) and await store.add_github(one)
        assert not await store.add_github(read_delivery("issues", told("issues", number=n, repo=repo)))
        [kept] = await store.list_github("pull", repo, long_ago, soon, [n])
        assert (kept.key, kept.event, kept.facts, kept.installation) == (one.key, one.event, one.facts, n) and kept.at.tzinfo
        assert len(await store.list_github("pull", repo.upper(), long_ago, soon, limit=1)) == 1
        assert await store.list_github("pull", repo, long_ago, soon, [n + 1]) == await store.list_github("pull", repo, long_ago, soon, []) == []
        assert await store.list_github("pull", repo, soon, soon, [n]) == []
        await apps.add_changes(user, "github", [f"{repo}#1@me"])
        assert [t for t, _ in await apps.find_changes("github", {f"{repo}#1@me", "x"}, long_ago)] == [f"{repo}#1@me"]
        assert await apps.find_changes("notion", {f"{repo}#1@me"}, long_ago) == []
        await pool.execute("UPDATE github_events SET at = now() - interval '8 days' WHERE key = $1", one.key)
        await store.add_github(read_delivery("pull_request", told(number=n + 1, repo=repo)))
        assert await pool.fetchval("SELECT count(*) FROM github_events WHERE key = $1", one.key) == 0
        await store.delete(user, skill.id)
    finally:
        await pool.close()
