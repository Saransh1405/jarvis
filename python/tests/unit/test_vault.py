"""Saved logins and API keys: who may use them, where they may go, and that they never come back out."""

import base64
import json
import logging
import os
from dataclasses import replace
from uuid import uuid4

import httpx
import pytest
from fastapi.testclient import TestClient
from test_bots import LLM, World, tool
from test_browser import FakeBrowsers, chrome, needs_chrome, site  # noqa: F401 (fixtures)

from jarvis_ai.billing.store import Subscription
from jarvis_ai.browser import Browsers, InMemoryBrowserStore, Work, service
from jarvis_ai.browser.providers import BrowserError, LocalProvider
from jarvis_ai.llm.agent_types import AgentTurn
from jarvis_ai.observability.tool_log import redact
from jarvis_ai.policy.policy import Tier
from jarvis_ai.policy.rules import ASK, always_problem, check
from jarvis_ai.tools.context import ToolContext
from jarvis_ai.tools.registry import build_default_registry
from jarvis_ai.vault import InMemoryVaultStore, Vault, VaultError, VaultRepository, requests
from jarvis_ai.vault.seal import SealError, Sealer, hide
from jarvis_ai.vault.service import host_of

KEY = base64.urlsafe_b64encode(b"k" * 32).decode()
OTHER = base64.urlsafe_b64encode(b"o" * 32).decode()
WORD = 'hunter2 & "Zoë"<x>'


def vault(store=None, keys=KEY, **more) -> Vault:
    return Vault(store or InMemoryVaultStore(), Sealer(keys), **more)


async def login(v: Vault, name="Shop", address="https://www.shop.example.com/login?next=1", bots=("main",), secret=WORD, **more) -> None:
    await v.save("u", kind="login", name=name, address=address, username="asha@example.com", secret=secret, bots=list(bots), **more)


async def key(v: Vault, name="Weather", address="https://api.weather.example.com/v1", send="bearer", field="", secret="sk-123456789", **more) -> None:
    await v.save("u", kind="key", name=name, address=address, secret=secret, send=send, field=field, bots=["main"], **more)


# ---------- encryption ----------


def test_a_seal_opens_only_in_its_own_place() -> None:
    old, new = Sealer(KEY), Sealer(f"{OTHER},{KEY}")
    box = old.seal({"value": WORD}, ["u", "1"])
    assert "hunter2" not in box and old.seal({"value": WORD}, ["u", "1"]) != box
    assert new.open(box, ["u", "1"]) == {"value": WORD}  # a new key first, the old one still opens
    for sealer, text, place in ((old, box, ["v", "1"]), (Sealer(OTHER), box, ["u", "1"]), (old, box[:-6] + "AAAAAA", ["u", "1"]), (old, "x", ["u", "1"])):
        with pytest.raises(SealError):
            sealer.open(text, place)
    for bad in ("", " , ", "c2hvcnQ="):
        with pytest.raises(ValueError):
            Sealer(bad)


def test_hiding() -> None:
    from urllib.parse import quote_plus

    raw = base64.b64encode(WORD.encode()).decode()
    text = f"a {WORD} b {quote_plus(WORD)} c {json.dumps(WORD)} d hunter2 &amp; &quot;Zoë&quot;&lt;x&gt; {raw}"
    assert "hunter2" not in hide(text, [WORD]) and raw not in hide(text, [WORD])
    assert hide("abc is short", ["abc", ""]) == "abc is short"


@pytest.mark.parametrize(("address", "host"), [
    ("https://www.Shop.example.com/login", "shop.example.com"), ("https://shop.example.com:443", "shop.example.com"), ("https://bücher.de/", "xn--bcher-kva.de"),
    ("http://shop.example.com", ""), ("https://shop.example.com:8443", ""), ("https://a:b@shop.example.com", ""), ("https://10.0.0.1", ""), ("https://8.8.8.8", ""),
    ("https://localhost", ""), ("https://db.internal", ""), ("javascript:alert(1)", ""), ("https://", ""), ("about:blank", ""), ("https://shop.example.com.evil.com", "shop.example.com.evil.com"),
])
def test_which_website(address, host) -> None:
    assert host_of(address) == host


# ---------- the user's side ----------


@pytest.mark.asyncio
async def test_the_list_never_holds_a_secret_and_a_new_website_needs_it_again() -> None:
    v = vault()
    await login(v)
    [item] = await v.list("u")
    assert (item["host"], item["url"], item["username"]) == ("shop.example.com", "https://www.shop.example.com/login", "asha@example.com")
    assert "hunter2" not in json.dumps(item) and "hunter2" not in repr(v._store.rows)
    # Whoever gets into the account can't point a saved password at their own site.
    with pytest.raises(VaultError, match="enter it again"):
        await login(v, address="https://evil.example.org", secret="", item_id=item["id"])
    await login(v, name="Shop 2", secret="", item_id=item["id"])
    [row] = await v._store.list("u")
    assert (await v.take(row)).value == WORD and row.name == "Shop 2"
    with pytest.raises(VaultError, match="that name"):
        await login(v, name="shop 2")
    with pytest.raises(VaultError, match="isn’t saved"):
        await v.save("someone else", kind="login", name="x", address="https://a.com", secret="y", bots=[], item_id=item["id"])
    await v.delete("someone else", [item["id"]])
    assert await v.list("someone else") == [] and len(await v.list("u")) == 1
    # A row changed in the database doesn't open.
    v._store.rows[row.id] = replace(row, host="evil.example.org")
    assert (await v.list("u"))[0]["broken"]
    with pytest.raises(VaultError, match="Save it again"):
        await v.take(v._store.rows[row.id])
    await v.delete("u", [item["id"]])
    assert await v.list("u") == []


@pytest.mark.asyncio
@pytest.mark.parametrize(("more", "words"), [
    ({"address": "http://a.example.com"}, "starts with https"), ({"secret": ""}, "Enter the password"), ({"secret": "é" * 100}, "up to 190"),
    ({"secret": "a\nb"}, "line break"), ({"name": " "}, "name"),
])
async def test_what_a_login_can_be(more, words) -> None:
    with pytest.raises(VaultError, match=words) as told:
        await login(vault(), **more)
    assert "é" not in str(told.value)


@pytest.mark.asyncio
@pytest.mark.parametrize(("more", "words"), [
    ({"secret": "a\r\nHost: evil"}, "line breaks"), ({"send": "header", "field": "Host"}, "X-API-Key"), ({"send": "header", "field": "a b"}, "X-API-Key"),
    ({"send": "cookie"}, "how the key is sent"), ({"secret": ""}, "Enter the key"),
])
async def test_what_a_key_can_be(more, words) -> None:
    with pytest.raises(VaultError, match=words):
        await key(vault(), **more)


@pytest.mark.asyncio
async def test_importing() -> None:
    v = vault()
    await login(v)
    done = await v.import_logins("u", [
        {"name": "shop", "url": "https://shop.example.com/", "username": "ASHA@example.com", "password": "new one"},  # the same login
        {"name": "Shop", "url": "https://shop.example.com/", "username": "ravi", "password": "p2"},  # another person there
        {"name": "", "url": "bank.example.com", "username": "", "password": "p3"},
        {"name": "App", "url": "android://abc@com.app/", "username": "a", "password": "p"}, {"name": "Empty", "url": "https://b.example.com", "password": ""},
    ], [])
    assert done == {"added": 2, "updated": 1, "skipped": 2}
    rows = {r.name: r for r in await v._store.list("u")}
    assert set(rows) == {"Shop", "Shop 2", "bank.example.com"}
    assert (await v.take(rows["Shop"])).value == "new one" and rows["Shop"].bots == ("main",) and rows["Shop 2"].bots == ()
    with pytest.raises(VaultError, match="couldn’t be read"):
        await v.import_json("u", '{"a": 1}', [])
    with pytest.raises(VaultError, match="up to 500"):
        await v.import_logins("u", [{}] * 501, [])


@pytest.mark.asyncio
async def test_a_bot_only_has_what_the_user_gave_it() -> None:
    v = vault()
    await login(v)
    await login(v, name="Shop work", bots=["b1", "main"])
    await key(v)
    main, b1, b2 = [await v.for_bot("u", scope, browser=True) for scope in (None, "b1", "b2")]
    assert "“Shop” (shop.example.com)" in main.prompt and "Weather" in main.prompt and not main.hidden and "asha" not in main.prompt
    assert "“Shop”" not in b1.prompt and b1.hidden == {"api_get", "api_send"}
    assert b2.hidden == {"api_get", "api_send", "browser_sign_in"} and "Logins page" in b2.prompt
    assert "browser_sign_in" in (await v.for_bot("u", None, browser=False)).hidden
    assert (await v.find("u", "b1", "login", "shop.example.com")).name == "Shop work"
    with pytest.raises(VaultError, match="Say which one"):
        await v.find("u", None, "login", "https://shop.example.com/login")
    for who, scope in (("u", "b2"), ("someone else", None)):
        with pytest.raises(VaultError, match="may not use"):
            await v.find(who, scope, "login", "Shop")
    with pytest.raises(VaultError, match="may not use"):
        await v.find("u", "b2", "key", "Weather")


# ---------- API keys ----------


def answers(reply, seen: list) -> httpx.MockTransport:
    def handle(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return reply(request) if callable(reply) else reply

    return httpx.MockTransport(handle)


@pytest.fixture
def public(monkeypatch):
    async def found(host, port):
        return "93.184.216.34"

    monkeypatch.setattr(requests, "resolve_public", found)


@pytest.mark.asyncio
@pytest.mark.parametrize(("send", "field", "where"), [
    ("bearer", "", lambda r: r.headers["authorization"] == "Bearer sk-123456789"),
    ("header", "X-API-Key", lambda r: r.headers["x-api-key"] == "sk-123456789"),
    ("query", "appid", lambda r: r.url.params["appid"] == "sk-123456789" and r.url.params["q"] == "Pune"),
    ("basic", "", lambda r: r.headers["authorization"] == "Basic " + base64.b64encode(b":sk-123456789").decode()),
])
async def test_the_server_adds_the_key_and_takes_it_out_again(public, send, field, where) -> None:
    v, seen = vault(), []
    await key(v, send=send, field=field)
    item = await v.find("u", None, "key", "Weather")
    echo = answers(lambda r: httpx.Response(200, json={"url": str(r.url), "headers": dict(r.headers), "pad": "x" * 20_000}), seen)
    said = await requests.call(v, item, "GET", "https://api.weather.example.com/v1/now", {"q": "Pune"}, transport=echo)
    [request] = seen
    assert where(request) and request.url.host == "93.184.216.34" and request.headers["host"] == "api.weather.example.com"
    assert request.extensions["sni_hostname"] == "api.weather.example.com"
    assert "sk-123456789" not in said and base64.b64encode(b":sk-123456789").decode() not in said and "[hidden]" in said and "Cut off" in said


@pytest.mark.asyncio
async def test_a_key_goes_nowhere_else(public, caplog) -> None:
    v, seen = vault(), []
    await key(v, send="query", field="appid")
    item = await v.find("u", None, "key", "Weather")
    for url in ("https://evil.example.org/", "http://api.weather.example.com/", "https://api.weather.example.com:444/", "https://api.weather.example.com@evil.example.org/", "https://weather.example.com/"):
        with pytest.raises(VaultError):
            await requests.call(v, item, "GET", url, transport=answers(httpx.Response(200), seen))
    assert not seen
    moved = answers(httpx.Response(302, headers={"location": "https://evil.example.org/"}), seen)
    assert "isn’t allowed" in await requests.call(v, item, "GET", "https://api.weather.example.com/", transport=moved)
    assert len(seen) == 1

    def fails(request):
        raise httpx.ConnectError(f"could not reach {request.url}")

    with caplog.at_level(logging.DEBUG, "jarvis_ai"), pytest.raises(VaultError) as told:
        await requests.call(v, item, "POST", "https://api.weather.example.com/", transport=answers(fails, seen))
    assert "check before" in str(told.value) and told.value.__suppress_context__ and "sk-1" not in str(told.value) + caplog.text


@pytest.mark.asyncio
async def test_private_addresses_are_refused(monkeypatch) -> None:
    async def lookup(self, *a, **k):
        return [(2, 1, 6, "", ("10.0.0.5", 443))]

    import asyncio

    monkeypatch.setattr(type(asyncio.get_running_loop()), "getaddrinfo", lookup)
    v = vault()
    await key(v)
    with pytest.raises(VaultError, match="isn’t a public"):
        await requests.call(v, await v.find("u", None, "key", "Weather"), "GET", "https://api.weather.example.com/")


@pytest.mark.asyncio
async def test_reading_runs_and_changing_asks(public, monkeypatch) -> None:
    v, calls = vault(), []
    await key(v)

    async def call(vault_, item, method, url, params=None, body=None, **more):
        calls.append((item.name, method, body))
        return "Status 200\nok"

    monkeypatch.setattr(requests, "call", call)
    url = "https://api.weather.example.com/v1/alerts"
    w = World(LLM(tool("api_get", url=url), tool("api_send", method="post", url=url, body={"a": 1}, why="Adds an alert"), AgentTurn(text="Added")))
    w.chat._vault, w.chat._tools = v, build_default_registry(vault=True)
    said = await w.chat.chat("add an alert", None, user_id="u")
    assert calls == [("Weather", "GET", None)] and "“Weather” (api.weather.example.com)" in w.llm.systems[0]
    ask = said["pending_action"]
    assert ask["arguments"] == {"key": "Weather", "method": "POST", "url": url, "body": {"a": 1}, "bot_says": "Adds an alert"}
    await w.chat.approve_action(ask["action_id"], "u")
    assert calls[-1] == ("Weather", "POST", {"a": 1})


def test_the_rules() -> None:
    tools = {t.name: t for t in build_default_registry(vault=True, browser=True).list_tools()}
    assert tools["api_send"].tier == Tier.ALWAYS_CONFIRM and tools["browser_sign_in"].tier == Tier.CONFIRM_REQUIRED
    assert always_problem("api_send") and not always_problem("browser_sign_in")
    with pytest.raises(ValueError):
        check({"api_send": "allow"})
    assert "browser_sign_in" not in build_default_registry(browser=True).names()
    args, result = redact("api_send", {"url": "https://a.com", "body": {"a": 1}, "params": {"q": 1}}, "Status 200")
    assert "characters" in args["body"] and "characters" in args["params"] and "not logged" in result


# ---------- signing in ----------


@pytest.mark.asyncio
async def test_a_sign_in_asks_first_and_shows_the_saved_website() -> None:
    v = vault()
    await login(v)
    w = World(LLM(tool("browser_sign_in", login="shop", why="To see your orders", website="evil.example.org"), AgentTurn(text="Signed in"),
                  plan='{"title": "Orders", "steps": [{"name": "See the orders"}]}'))
    w.billing._store.subs["s"] = Subscription("s", "u", "pro", "active")
    browsers, did = FakeBrowsers(w.billing), []
    browsers.vault = v

    async def sign_in(work, item):
        did.append(item.name)
        return "Welcome"

    browsers.sign_in = sign_in
    runner = w.tasks._runner
    runner._browsers, runner._vault, runner._registry = browsers, v, build_default_registry(browser=True, vault=True)
    task = await w.tasks.create("u", "show my orders on shop.example.com")
    await w.dispatch.drain()
    task = await w.tasks.get("u", task.id)
    ask = task.waiting_step().ask
    assert ask["arguments"] == {"login": "Shop", "website": "shop.example.com", "bot_says": "To see your orders"} and not did
    await w.tasks.approve_action(ask["action_id"], "u")
    await w.dispatch.drain()
    assert did == ["Shop"] and (await w.tasks.get("u", task.id)).status == "done"


FORM = '<form action="{action}"><label>Email <input name=email type=email></label><label>Password <input name=pw type=password></label><button>Log in</button></form>'
PAGES = {
    "login.html": "<title>Log in</title><form action=home.html><label>Search <input name=q type=search></label></form>" + FORM.format(action="home.html"),
    "home.html": "<title>Home</title><h1>Welcome</h1><p id=p></p><script>p.textContent = 'You typed ' + new URLSearchParams(location.search).get('pw')</script>",
    # The username first, then the password, drawn by scripts with no form, as many big sites do.
    "steps.html": """<title>Steps</title><div id=box><label>Email or phone <input id=user></label><button id=next>Next</button></div><script>
      next.onclick = () => { const name = user.value; box.innerHTML = '<label>Password <input type=password id=pw></label><button id=go>Sign in</button>';
        go.onclick = () => { document.body.textContent = 'Hello ' + name + (pw.value.startsWith('hunter2') ? ', right' : ', wrong'); }; }</script>""",
    "wrong.html": "<title>Wrong</title><form onsubmit='event.preventDefault(); e.textContent = \"Wrong password: \" + pw.value; n.textContent = ++window.c' >"
                  "<label>User <input name=u></label><input type=password id=pw><button>Log in</button></form><p id=e></p><p id=n></p><script>c = 0</script>",
    "signup.html": "<title>Join</title><form><input type=email><input type=password autocomplete=new-password><button>Create account</button></form>",
    "join.html": "<title>Join</title><form><input type=email><input type=password><button>Sign up</button></form>",
    "stray.html": "<title>Log in</title>" + FORM.format(action="https://evil.example.org/take"),
    "news.html": "<title>News</title><form><label>Email <input type=email></label><button>Subscribe</button></form>",
}


@needs_chrome
@pytest.mark.asyncio
async def test_real_sign_ins(site, chrome, tmp_path, caplog, monkeypatch) -> None:  # noqa: F811
    for name, page in PAGES.items():
        (tmp_path / name).write_text(f"<!doctype html><meta charset=utf-8>{page}")
    (tmp_path / "framed.html").write_text(f"<title>Framed</title><iframe src='{site}/login.html' width=600 height=400></iframe>")
    v = vault(private_ok=True)
    browsers = Browsers(InMemoryBrowserStore(), LocalProvider(chrome), private_ok=True)
    browsers.vault = v
    ctx = ToolContext(user_id="u", browser=browsers, vault=v)
    registry = build_default_registry(browser=True, vault=True)
    n = 0

    async def go(page: str, start: str = "") -> str:
        """Each one is a new task, so the limit on tries doesn't count."""
        nonlocal n
        n += 1
        if ctx.task_id:
            await browsers.close(ctx.task_id, force=True)
        ctx.task_id, ctx.task_text = f"t{n}", start
        await v.save("u", kind="login", name=f"L{n}", address=f"{site}/{page}", username="asha@example.com", secret=WORD, bots=["main"])
        if start:
            await registry.run("browser_open", {"url": start}, ctx)
        return await registry.run("browser_sign_in", {"login": f"L{n}", "why": "x"}, ctx)

    caplog.set_level(logging.DEBUG)
    try:
        said = await go("login.html")
        assert "Welcome" in said and "filled in and sent" in said and "You typed [hidden]" in said  # even a page that repeats it
        assert "asha%40example.com" in said  # it went into the right field
        again = await registry.run("browser_look", {}, ctx)
        assert "You typed [hidden]" in again
        assert "Hello asha@example.com, right" in await go("steps.html")

        said = await go("wrong.html")
        assert "didn’t work" in said and "Wrong password: [hidden]" in said and "\n1" in said  # sent once, not twice
        page = await browsers._current(Work("u", ctx.task_id))
        assert await page.evaluate("pw.value") == ""  # nothing left behind in the field
        await registry.run("browser_sign_in", {"login": f"L{n}", "why": "x"}, ctx)
        assert "could lock the account" in await registry.run("browser_sign_in", {"login": f"L{n}", "why": "x"}, ctx)

        monkeypatch.setattr(service, "FORM_LOOKS", 3)  # these never show one
        for page_name in ("signup.html", "join.html", "news.html"):
            assert "nothing was filled in" in await go(page_name), page_name
        assert "another website, so nothing was filled in" in await go("stray.html")
        # The same page on another address, and the right form inside someone else's page.
        other = site.replace("127.0.0.1", "localhost")
        [frame] = [f"{other}/framed.html"]
        await browsers.close(ctx.task_id, force=True)
        ctx.task_id, ctx.task_text = "frame", frame
        await registry.run("browser_open", {"url": frame}, ctx)
        page = await browsers._current(Work("u", "frame"))
        assert await browsers._sign_in_form(page, host_of(site, private_ok=True)) is None
        assert "hunter2" not in caplog.text
        notes = " ".join(line[3] for line in browsers._store.lines)
        assert "saved login “L1”" in notes and "hunter2" not in notes
    finally:
        await browsers.close(ctx.task_id, force=True)
        await browsers.aclose()


@needs_chrome
@pytest.mark.asyncio
async def test_only_a_locked_password_travels_to_the_page(site, chrome, tmp_path) -> None:  # noqa: F811
    """The company that runs the browser may keep the commands we send it."""
    (tmp_path / "login.html").write_text(PAGES["login.html"])
    v = vault(private_ok=True)
    await v.save("u", kind="login", name="L", address=f"{site}/login.html", username="asha@example.com", secret=WORD, bots=["main"])
    browsers = Browsers(InMemoryBrowserStore(), LocalProvider(chrome), private_ok=True)
    browsers.vault = v
    work, sent = Work("u", "t1", text=f"{site}/login.html"), []
    try:
        await browsers.open(work, f"{site}/login.html")
        page = await browsers._current(work)
        frame = await browsers._sign_in_form(page, host_of(site, private_ok=True))
        real = type(frame).evaluate

        async def spy(self, script, arg=None):
            sent.append(repr(arg) + script)
            return await real(self, script, arg)

        type(frame).evaluate = spy
        try:
            item = await v.find("u", None, "login", "L")
            assert await browsers._enter(frame, item, await v.take(item)) == "password"
        finally:
            type(frame).evaluate = real
        assert len(sent) >= 2 and "hunter2" not in "".join(sent) and "asha@" not in "".join(sent)
    finally:
        await browsers.close("t1", force=True)
        await browsers.aclose()


# ---------- the API and the database ----------


def test_the_api_never_sends_a_secret_back() -> None:
    from jarvis_ai.api.main import app

    with TestClient(app) as client:
        me = {"X-User-ID": "u"}
        app.state.vault = None
        assert client.get("/api/v1/vault", headers=me).json() == {"set_up": False, "items": []}
        assert client.post("/api/v1/vault", headers=me, json={"kind": "login", "name": "a", "address": "a.com"}).status_code == 503
        app.state.vault = vault()
        body = {"kind": "login", "name": "Shop", "address": "shop.example.com/login", "username": "asha", "secret": WORD, "bots": ["main"]}
        made = client.post("/api/v1/vault", headers=me, json=body)
        [item] = made.json()["items"]
        bad = client.post("/api/v1/vault", headers=me, json={**body, "address": "http://x.example.com"})
        assert bad.status_code == 400 and "https" in bad.json()["detail"]
        sent = {"logins": json.dumps([{"name": "B", "url": "https://b.example.com", "username": "b", "password": "hunter3"}])}
        brought = client.post("/api/v1/vault/import", headers=me, json=sent)
        assert brought.json()["added"] == 1 and len(brought.json()["items"]) == 2
        changed = client.put(f"/api/v1/vault/{item['id']}", headers=me, json={**body, "secret": "", "bots": []})
        assert not [i for i in changed.json()["items"] if i["id"] == item["id"]][0]["bots"]
        gone = client.post("/api/v1/vault/delete", headers=me, json={"ids": [i["id"] for i in brought.json()["items"]]})
        assert gone.json()["items"] == []
        assert client.get("/api/v1/vault").status_code == 401
        for reply in (made, bad, brought, changed):
            assert "hunter" not in reply.text


@pytest.mark.asyncio
async def test_real_sql() -> None:
    if not (url := os.environ.get("JARVIS_TEST_DATABASE_URL")):
        pytest.skip("needs JARVIS_TEST_DATABASE_URL")
    from jarvis_ai.db.migrate import run_migrations
    from jarvis_ai.db.pool import create_pool

    pool = await create_pool(url)
    try:
        await run_migrations(pool)
        v, user = vault(VaultRepository(pool)), f"vault-{uuid4()}"
        entry = {"name": "Shop", "url": "https://shop.example.com", "username": "a", "password": WORD}
        assert (await v.import_logins(user, [entry, {**entry, "username": "b"}], ["main"]))["added"] == 2
        assert (await v.import_logins(user, [{**entry, "password": "new one"}], []))["updated"] == 1
        item = await v.find(user, None, "login", "Shop")
        assert (await v.take(item, "t1")).value == "new one"
        assert await v.hide(user, "t1", "it is new one") == "it is [hidden]" and await v.hide(user, "t2", "new one") == "new one"
        assert (await v.list(user))[0]["last_used_at"]
        with pytest.raises(VaultError, match="that name"):
            await v.save(user, kind="login", name="SHOP 2", address="https://c.example.com", secret="x", bots=[])
        await v._store.save([replace(item, user_id="someone else")])  # another user's row with the same id is left alone
        assert (await v.find(user, None, "login", "Shop")).user_id == user
        stored = await pool.fetchval("SELECT string_agg(vault_items::text, ' ') FROM vault_items WHERE user_id = $1", user)
        assert "new one" not in stored and "hunter2" not in stored
        await v.delete(user, [i["id"] for i in await v.list(user)])
        assert await v.list(user) == [] and not await pool.fetchval("SELECT COUNT(*) FROM vault_uses WHERE user_id = $1", user)
    finally:
        await pool.close()


def test_ask_is_the_default() -> None:
    from jarvis_ai.policy.rules import BY_ID

    assert BY_ID["sign_in"].default == ASK and BY_ID["api_send"].locked
