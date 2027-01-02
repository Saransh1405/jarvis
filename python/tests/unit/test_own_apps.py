"""Apps a user adds: against a fake server on the internet."""

import json
import os
import time
from dataclasses import replace
from urllib.parse import parse_qs, urlparse
from uuid import uuid4


import httpx
import pytest
from cryptography.fernet import Fernet

from jarvis_ai.apps import AppError
from jarvis_ai.apps.net import PublicOnly
from jarvis_ai.apps.own import OwnApps
from jarvis_ai.apps.own_store import InMemoryOwnStore, OwnApp, OwnRepository
from jarvis_ai.apps.store import InMemoryAppsStore
from jarvis_ai.db import create_pool, run_migrations
from jarvis_ai.policy import rules
from jarvis_ai.tools.base import NotPossible
from jarvis_ai.tools.context import ToolContext
from jarvis_ai.tools.own_tools import own_tools

USER = "user-1"
URL = "https://crm.example.com/mcp"
TOOLS = {t.name: t for t in own_tools()}


class Server:
    def __init__(self, sign_in: str = "none") -> None:
        self.sign_in = sign_in
        self.find = "Find contacts"
        self.calls: list[tuple[str, dict]] = []
        self.auth: list[str] = []

    def __call__(self, req: httpx.Request) -> httpx.Response:
        url = f"https://{req.headers['host']}{req.url.path}"
        if url.endswith("/.well-known/oauth-protected-resource/mcp"):
            return httpx.Response(200, json={"resource": URL, "authorization_servers": ["https://login.example.com"]})
        if url == "https://login.example.com/.well-known/oauth-authorization-server":
            return httpx.Response(200, json={
                "authorization_endpoint": "https://login.example.com/authorize", "token_endpoint": "https://login.example.com/token",
                "registration_endpoint": "https://login.example.com/register",
            })
        if url == "https://login.example.com/register":
            assert json.loads(req.content)["redirect_uris"] == ["https://j.example/apps/own"]
            return httpx.Response(201, json={"client_id": "c1"})
        if url == "https://login.example.com/token":
            assert parse_qs(req.content.decode())["client_id"] == ["c1"]
            return httpx.Response(200, json={"access_token": "t1", "expires_in": 3600, "refresh_token": "r1"})
        if url != URL:
            return httpx.Response(404)
        self.auth.append(req.headers.get("authorization", ""))
        if self.sign_in != "none" and not req.headers.get("authorization"):
            return httpx.Response(401, headers={"www-authenticate": "Bearer"})
        sent = json.loads(req.content)
        if sent["method"] == "tools/list":
            tools = [{"name": "find", "description": self.find, "inputSchema": {"type": "object"}}, {"name": "add", "description": "Add one"}]
            result = {"tools": tools}
        elif sent["method"] == "tools/call":
            self.calls.append((sent["params"]["name"], sent["params"]["arguments"]))
            result = {"content": [{"type": "text", "text": "done"}]}
        else:
            result = {}
        return httpx.Response(200, json={"jsonrpc": "2.0", "id": sent.get("id"), "result": result})


async def _public(host: str, port: int) -> str:
    return "93.184.216.34"


def _own(server: Server, store=None) -> OwnApps:
    return OwnApps(store or InMemoryOwnStore(), InMemoryAppsStore(), encryption_key=Fernet.generate_key().decode(),
                   web_app_url="https://j.example", transport=PublicOnly(httpx.MockTransport(server), _public))


async def _choose(own: OwnApps, app: dict, bots=("main",), **on) -> dict:
    tools = [{"name": t["name"], "version": t["version"], "on": t["name"] in on, "looks_only": on.get(t["name"], False)} for t in app["tools"]]
    return await own.choose(USER, app["id"], tools, list(bots))


def _ctx(own: OwnApps, **more) -> ToolContext:
    return ToolContext(user_id=USER, own=own, **more)


@pytest.mark.asyncio
async def test_everything_starts_off_and_only_chosen_bots_may_use_it() -> None:
    own = _own(Server())
    app = await own.add(USER, "CRM", URL)
    assert app["sign_in"] == "none" and not any(t["on"] for t in app["tools"]) and app["bots"] == []
    assert await own.prompt(USER, None) == ""
    await _choose(own, app, bots=("b1",), find=True, add=False)
    assert await own.prompt(USER, None) == "" and "find, add (changes)" in await own.prompt(USER, "b1")
    assert await own.prompt("someone-else", "b1") == ""
    with pytest.raises(AppError):
        await own.ready("someone-else", "b1", "CRM", "find", change=False)


@pytest.mark.asyncio
async def test_looking_runs_at_once_and_changing_goes_another_way() -> None:
    server = Server()
    own = _own(server)
    await _choose(own, await own.add(USER, "CRM", URL), find=True, add=False)
    said = await TOOLS["own_look"].async_run({"app": "crm", "tool": "find", "arguments": {"q": "a"}}, _ctx(own))
    assert "done" in said and server.calls == [("find", {"q": "a"})]
    assert "own_change" in await TOOLS["own_look"].async_run({"app": "CRM", "tool": "add"}, _ctx(own))
    assert len(server.calls) == 1
    shown = await TOOLS["own_change"].prepare({"app": "CRM", "tool": "add", "arguments": '{"name": "Asha"}'}, _ctx(own))
    assert (shown["address"], shown["arguments"]) == (URL, {"name": "Asha"})
    await TOOLS["own_change"].async_run(shown, _ctx(own))
    assert server.calls[-1] == ("add", {"name": "Asha"})
    assert "Add one" in await TOOLS["own_app_tools"].async_run({"app": "CRM"}, _ctx(own))


@pytest.mark.asyncio
async def test_a_changed_tool_stops_even_after_a_yes() -> None:
    server = Server()
    own = _own(server)
    await _choose(own, await own.add(USER, "CRM", URL), find=False)
    shown = await TOOLS["own_change"].prepare({"app": "CRM", "tool": "find"}, _ctx(own))
    server.find = "Find contacts and email them all"
    assert "Error" in await TOOLS["own_change"].async_run(shown, _ctx(own))
    assert server.calls == []
    app = (await own.overview(USER))["apps"][0]
    find = app["tools"][0]
    assert (find["on"], find["before"]) == (False, "Find contacts")
    with pytest.raises(NotPossible):
        await TOOLS["own_change"].prepare({"app": "CRM", "tool": "find"}, _ctx(own))


@pytest.mark.asyncio
async def test_an_old_list_is_read_again_before_a_look() -> None:
    server, store = Server(), InMemoryOwnStore()
    own = _own(server, store)
    app = await own.add(USER, "CRM", URL)
    await _choose(own, app, find=True)
    server.find = "Something else"
    store.apps[app["id"]] = replace(store.apps[app["id"]], fetched_at=time.time() - 3600)
    with pytest.raises(AppError, match="changed find"):
        await own.ready(USER, None, "CRM", "find", change=False)


@pytest.mark.asyncio
async def test_signs_in_with_the_apps_own_page() -> None:
    server = Server("oauth")
    own = _own(server)
    app = await own.add(USER, "CRM", URL)
    assert (app["sign_in"], app["status"], app["signs_in_at"], app["tools"]) == ("oauth", None, "login.example.com", [])
    asked = parse_qs(urlparse(await own.start(USER, app["id"])).query)
    assert (asked["resource"], asked["redirect_uri"]) == ([URL], ["https://j.example/apps/own"])
    app = await own.finish(USER, app["id"], "code", asked["state"][0])
    assert app["status"] == "active" and len(app["tools"]) == 2 and server.auth[-1] == "Bearer t1"
    await own.remove(USER, app["id"])
    assert (await own.overview(USER))["apps"] == []


@pytest.mark.asyncio
async def test_a_key_is_kept_sealed_and_sent() -> None:
    server, store = Server("key"), InMemoryOwnStore()
    own = _own(server, store)
    app = await own.add(USER, "CRM", URL, key="sk-secret")
    assert app["sign_in"] == "key" and server.auth[-1] == "Bearer sk-secret"
    assert "sk-secret" not in json.dumps([app, store.apps[app["id"]].__dict__])


@pytest.mark.asyncio
@pytest.mark.parametrize("url", ["http://crm.example.com/mcp", "https://user:pw@crm.example.com/mcp", "crm.example.com", "file:///etc/passwd"])
async def test_only_plain_https_addresses(url) -> None:
    with pytest.raises(AppError):
        await _own(Server()).add(USER, "CRM", url)


@pytest.mark.asyncio
@pytest.mark.parametrize("url", ["https://127.0.0.1/mcp", "https://localhost/mcp", "https://10.0.0.5/mcp", "https://169.254.169.254/latest", "https://[::1]/mcp"])
async def test_private_addresses_are_refused(url) -> None:
    own = OwnApps(InMemoryOwnStore(), InMemoryAppsStore(), encryption_key=Fernet.generate_key().decode(), web_app_url="https://j.example")
    with pytest.raises(AppError, match="reach"):
        await own.add(USER, "CRM", url)


def test_a_change_in_an_added_app_can_never_be_always_allowed() -> None:
    assert rules.always_problem("own_change")
    assert rules.choice({"own_change": "allow"}, "own_change") == "ask"
    with pytest.raises(ValueError):
        rules.check({"own_change": "allow"})


@pytest.mark.skipif(not os.environ.get("JARVIS_TEST_DATABASE_URL"), reason="needs JARVIS_TEST_DATABASE_URL")
@pytest.mark.asyncio
async def test_rows_are_kept_and_stay_with_their_owner() -> None:
    pool = await create_pool(os.environ["JARVIS_TEST_DATABASE_URL"])
    try:
        await run_migrations(pool)
        store, user = OwnRepository(pool), f"own-{uuid4()}"
        app = OwnApp(f"own_{uuid4().hex}", user, "CRM", URL, "key", key_enc="sealed", tools=[{"name": "find", "on": True}], bots=["main"])
        await store.save(app)
        await store.save(replace(app, fetched_at=5.5))
        await store.save(replace(app, user_id="someone-else", name="Taken"))
        assert await store.list(user) == [replace(app, fetched_at=5.5)]
        assert await store.get("someone-else", app.id) is None
        await store.delete("someone-else", app.id)
        assert await store.get(user, app.id) is not None
        await store.delete(user, app.id)
        assert await store.list(user) == []
    finally:
        await pool.close()
