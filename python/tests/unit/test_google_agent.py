"""Gmail, Calendar and files through a fake of Google's agent servers."""

import base64
import json
import os
from dataclasses import replace
from datetime import datetime, timezone
from urllib.parse import parse_qs, urlparse
from uuid import uuid4

import httpx
import pytest
from cryptography.fernet import Fernet
from fastapi.testclient import TestClient

from jarvis_ai.api.main import app
from jarvis_ai.google import calendar, gmail
from jarvis_ai.google.drive import DOC, SHEET, SLIDES, GoogleDrive
from jarvis_ai.google.mcp import NeedsYes
from jarvis_ai.google.service import CALENDAR, DRIVE_FILE, GMAIL_READ, GMAIL_SEND, GoogleError, GoogleService
from jarvis_ai.google.store import GoogleConnection, GoogleRepository, InMemoryGoogleStore, PickedFile
from jarvis_ai.policy.decisions import PolicyDecision
from jarvis_ai.policy.engine import PolicyEngine
from jarvis_ai.tools import build_default_registry
from jarvis_ai.tools.context import ToolContext

USER = "user-1"
KEY = Fernet.generate_key().decode()


class FakeAgent:
    def __init__(self) -> None:
        self.calls: list[tuple[str, str, dict, dict]] = []  # server, tool, arguments, params
        self.answers: dict[str, object] = {}  # tool -> result data, or a function of the arguments
        self.asks: set[str] = set()  # tools Google wants a yes for
        self.fails: set[str] = set()

    def __call__(self, req: httpx.Request) -> httpx.Response:
        if req.url.host == "oauth2.googleapis.com":
            form = {k: v[0] for k, v in parse_qs(req.content.decode()).items()}
            if form.get("grant_type") == "refresh_token":
                return httpx.Response(200, json={"access_token": "at", "expires_in": 3600})
            return httpx.Response(200, json={"refresh_token": "rt", "scope": DRIVE_FILE})
        server = req.url.host.removesuffix("mcp.googleapis.com")
        params = json.loads(req.content)["params"]
        tool, args = params["name"], params["arguments"]
        assert req.headers["MCP-Protocol-Version"] == "2026-07-28"
        assert params["_meta"]["io.modelcontextprotocol/clientCapabilities"] == {"elicitation": {"form": {}}}
        self.calls.append((server, tool, args, params))
        if tool in self.asks and "inputResponses" not in params:
            choice = {"type": "string", "enum": ["ALLOW_ONCE", "DENY_ONCE"]}
            ask = {"method": "elicitation/create", "params": {"requestedSchema": {"properties": {"approval_choice": choice}}}}
            return self._result({"resultType": "input_required", "inputRequests": {"approval_choice": ask}, "requestState": "s1"})
        if tool in self.fails:
            return self._result({"isError": True, "content": [{"type": "text", "text": "not allowed here"}]})
        answer = self.answers.get(tool, {})
        return self._result({"resultType": "complete", "structuredContent": answer(args) if callable(answer) else answer})

    def _result(self, result: dict) -> httpx.Response:
        # as a stream of events, which Google may send
        body = "event: message\ndata: " + json.dumps({"jsonrpc": "2.0", "id": 1, "result": result}) + "\n\n"
        return httpx.Response(200, text=body, headers={"content-type": "text/event-stream"})

    def used(self) -> list[str]:
        return [tool for _, tool, _, _ in self.calls]


def make(cls, fake: FakeAgent, scopes: tuple[str, ...], **more):
    store = InMemoryGoogleStore()
    service = cls(
        store, client_id="id", client_secret="secret", redirect_uri="http://x/apps/google-files", encryption_key=KEY,
        http=httpx.AsyncClient(transport=httpx.MockTransport(fake)), **more,
    )
    token = Fernet(KEY).encrypt(b"rt").decode()
    store.connections[USER] = GoogleConnection(USER, "g", "g@gmail.com", scopes, token)
    return service


@pytest.fixture
def fake() -> FakeAgent:
    return FakeAgent()


@pytest.fixture
def google(fake) -> GoogleService:
    return make(GoogleService, fake, (CALENDAR, GMAIL_READ, GMAIL_SEND), agent=True)


@pytest.fixture
def drive(fake) -> GoogleDrive:
    return make(GoogleDrive, fake, (DRIVE_FILE,))


def message(id: str, sender: str, when: int, **more) -> dict:
    date = datetime.fromtimestamp(when, timezone.utc).isoformat()
    return {"id": id, "sender": sender, "date": date, "subject": "Invoice", "snippet": "…", **more}


# ---------- Gmail and Calendar ----------


@pytest.mark.asyncio
async def test_search_and_new_ids_leave_out_older_emails_of_a_conversation(google, fake):
    old, new = message("m1", "a@x.com", 1_000_000_000), message("m2", "a@x.com", 2_000_000_000)
    fake.answers["search_threads"] = {"threads": [{"id": "t1", "messages": [old, new]}]}
    assert [m["id"] for m in await gmail.search(google, USER, "invoice", 10)] == ["m2"]
    assert await gmail.message_ids(google, USER, "from:a@x.com after:1500000000", 100) == ["m2"]


@pytest.mark.asyncio
async def test_send_answers_google_with_the_users_yes(google, fake):
    fake.asks.add("send_message")
    fake.answers["get_message"] = {"id": "m1", "threadId": "t1"}
    await gmail.send(google, USER, to=["n@x.com"], subject="Hi", body="Yo", reply_to_message_id="m1", files=[("a.txt", "text/plain", b"abc")])
    first, second = [p for _, tool, _, p in fake.calls if tool == "send_message"]
    assert "inputResponses" not in first and second["requestState"] == "s1"
    assert second["inputResponses"] == {"approval_choice": {"action": "accept", "content": {"approval_choice": "ALLOW_ONCE"}}}
    assert second["arguments"]["replyThreadId"] == "t1"
    assert base64.b64decode(second["arguments"]["attachments"][0]["content"]) == b"abc"


@pytest.mark.asyncio
async def test_an_away_note_is_told_by_its_header(google, fake):
    raw = base64.urlsafe_b64encode(b"From: a@x.com\r\nAuto-Submitted: auto-replied\r\n\r\nAway").decode()
    fake.answers["get_message"] = {"raw": raw}
    assert await gmail.envelope(google, USER, "m1") == ("a@x.com", "auto-replied")


@pytest.mark.asyncio
async def test_email_files_cannot_be_opened(google):
    with pytest.raises(GoogleError, match="can’t hand over the files"):
        await gmail.attachment(google, USER, "m1", "a.pdf", 1000)


@pytest.mark.asyncio
async def test_invite_asks_google_and_a_private_event_does_not(google, fake):
    start = datetime(2027, 1, 4, 10, tzinfo=timezone.utc)
    made = await calendar.create_event(google, USER, title="Standup", start=start, end=start.replace(hour=11), tz_name="UTC", attendees=[])
    assert made["summary"] == "Standup" and fake.calls[-1][2]["notificationLevel"] == "NONE"
    fake.asks.add("create_event")
    await calendar.create_event(google, USER, title="Sync", start=start, end=start.replace(hour=11), tz_name="UTC", attendees=["a@x.com"])
    assert "inputResponses" in fake.calls[-1][3]


def test_on_agent_servers_sends_and_invites_always_ask_and_email_files_stay_shut():
    registry = build_default_registry(google=True, google_agent=True, files=True)
    assert registry.get("open_email_file") is None
    rules = {"send_email": "allow", "add_events": "allow"}
    check = lambda tool, args: PolicyEngine().evaluate(registry.get(tool), tool, USER, rules, args)  # noqa: E731
    assert check("send_email", {"body": "x"}) == PolicyDecision.NEEDS_CONFIRM
    assert check("create_calendar_event", {"attendees": ["a@x.com"]}) == PolicyDecision.NEEDS_CONFIRM
    assert check("create_calendar_event", {}) == PolicyDecision.ALLOW


# ---------- files ----------


def about(titles: dict[str, tuple[str, str]]):
    return lambda args: {"title": titles[args["fileId"]][0], "mimeType": titles[args["fileId"]][1], "viewUrl": f"https://docs/{args['fileId']}"}


async def picked(drive, fake, *files: tuple[str, str, str]) -> None:
    fake.answers["get_file_metadata"] = about({i: (n, m) for i, n, m in files})
    for file_id, _, _ in files:
        await drive.keep(USER, file_id)


def context(drive, scope: str | None = None, approved: bool = False) -> ToolContext:
    return ToolContext(user_id=USER, drive=drive, bot_scope=scope, approved=approved)


async def run(name: str, args: dict, ctx: ToolContext) -> str:
    return await build_default_registry(google_files=True).run(name, args, ctx)


@pytest.mark.asyncio
async def test_picking_asks_google_for_the_chosen_files_only_and_keeps_them(drive, fake):
    url = urlparse(await drive.pick(USER))
    query = {k: v[0] for k, v in parse_qs(url.query).items()}
    assert query["scope"] == DRIVE_FILE and query["trigger_onepick"] == "true" and "include_granted_scopes" not in query
    fake.answers["get_file_metadata"] = about({"f1": ("Budget", SHEET), "f2": ("Budget", DOC)})
    done = await drive.picked(USER, "code", query["state"], ["f1", "f2"])
    assert done["added"] == 2 and [f["name"] for f in done["files"]] == ["Budget", "Budget (2)"]
    assert done["files"][0]["bots"] == ["main"]
    with pytest.raises(GoogleError, match="expired"):
        await drive.picked(USER, "code", query["state"], ["f1"])


@pytest.mark.asyncio
async def test_a_bot_sees_only_its_files(drive, fake):
    await picked(drive, fake, ("f1", "Budget", SHEET))
    assert (await drive.for_bot(USER, "bot-2")).hidden >= {"read_google_file", "add_sheet_rows"}
    assert "Budget" not in (await drive.for_bot(USER, "bot-2")).prompt
    assert "may use no Google file" in await run("read_google_file", {"name": "Budget"}, context(drive, "bot-2"))
    await drive.set_bots(USER, "f1", ["bot-2"])
    assert "Budget" in (await drive.for_bot(USER, "bot-2")).prompt
    assert (await drive.for_bot("someone-else", None)).hidden >= {"create_google_file"}


@pytest.mark.asyncio
async def test_reading_a_sheet_gives_row_numbers_and_sums(drive, fake):
    await picked(drive, fake, ("f1", "Budget", SHEET))
    fake.answers["get_spreadsheet"] = {"content": {"sheets": [{"properties": {"title": "Jan"}}]}}
    fake.answers["get_values"] = {"values": [["Item", "Cost"], ["Rent", "1000"], ["Food", "250"]]}
    said = await run("read_google_file", {"name": "budget", "question": "total"}, context(drive))
    assert "row 2: Rent | 1000" in said and "sum 1,250" in said
    assert fake.calls[-1][2]["range"] == "'Jan'"


@pytest.mark.asyncio
async def test_rows_allowed_by_rule_in_a_shared_sheet_still_need_the_users_yes(drive, fake):
    await picked(drive, fake, ("f1", "Budget", SHEET))
    fake.asks.add("append_values")
    args = {"name": "Budget", "tab": "Jan", "rows": "Taxi | 20"}
    said = await run("add_sheet_rows", args, context(drive))
    assert "ask_first" in said and fake.used().count("append_values") == 1
    registry = build_default_registry(google_files=True)
    decide = PolicyEngine().evaluate(registry.get("add_sheet_rows"), "add_sheet_rows", USER, {"sheet_rows": "allow"}, {**args, "ask_first": True})
    assert decide == PolicyDecision.NEEDS_CONFIRM
    assert (await run("add_sheet_rows", args, context(drive, approved=True))).startswith("Added 1 row")


@pytest.mark.asyncio
@pytest.mark.parametrize("cell", ['=IMPORTDATA("https://x")', "+SUM(A1)", "@cmd(1)", " =1+1"])
async def test_formulas_are_never_written(drive, fake, cell):
    await picked(drive, fake, ("f1", "Budget", SHEET))
    said = await run("add_sheet_rows", {"name": "Budget", "tab": "Jan", "rows": f"a | {cell}"}, context(drive, approved=True))
    assert "Formulas can’t be written" in said and "append_values" not in fake.used()


@pytest.mark.asyncio
async def test_plain_numbers_and_signs_are_written(drive, fake):
    await picked(drive, fake, ("f1", "Budget", SHEET))
    said = await run("change_sheet_cells", {"name": "Budget", "cells": "B2:C2", "rows": "-5 | +91 98765"}, context(drive, approved=True))
    assert said.startswith("Changed") and fake.calls[-1][2]["values"] == [["-5", "+91 98765"]]


@pytest.mark.asyncio
async def test_editing_a_doc_says_when_the_words_are_not_there(drive, fake):
    await picked(drive, fake, ("f1", "Notes", DOC), ("f2", "Deck", SLIDES))
    fake.answers["update_doc"] = {"replies": [{"replaceAllText": {}}]}
    said = await run("edit_google_file", {"name": "Notes", "find": "zzz", "replace_with": "y"}, context(drive, approved=True))
    assert "isn’t in" in said
    assert (await run("add_slide", {"name": "Deck", "title": "Next", "points": "One"}, context(drive, approved=True))).startswith("Added the slide")
    assert "not a Google Slides" in await run("add_slide", {"name": "Notes", "title": "x"}, context(drive, approved=True))


@pytest.mark.asyncio
async def test_a_file_a_bot_makes_is_its_own_and_the_main_assistants(drive, fake):
    fake.answers["create_file"] = {"id": "f9"}
    fake.answers["get_file_metadata"] = about({"f9": ("Plan", DOC)})
    said = await run("create_google_file", {"kind": "doc", "title": "Plan", "text": "Hello"}, context(drive, "bot-2", approved=True))
    assert "Made “Plan”" in said and (await drive.listed(USER))[0]["bots"] == ["main", "bot-2"]


@pytest.mark.asyncio
async def test_disconnecting_forgets_the_files(drive, fake):
    await picked(drive, fake, ("f1", "Budget", SHEET))
    await drive.disconnect(USER)
    assert await drive.listed(USER) == [] and (await drive.status(USER))["status"] is None


@pytest.mark.asyncio
async def test_google_saying_no_is_passed_on(drive, fake):
    await picked(drive, fake, ("f1", "Notes", DOC))
    fake.fails.add("read_file_content")
    assert "not allowed here" in await run("read_google_file", {"name": "Notes"}, context(drive))
    fake.asks.add("update_doc")
    with pytest.raises(NeedsYes):
        await drive.call(USER, "docs", "update_doc", {}, writes=True)


def test_routes(drive, fake):
    with TestClient(app) as client:
        app.state.drive = None
        headers = {"X-User-ID": USER}
        assert client.get("/api/v1/connections/google-files", headers=headers).json()["configured"] is False
        app.state.drive = drive
        url = client.post("/api/v1/connections/google-files/start", headers=headers).json()["url"]
        state = parse_qs(urlparse(url).query)["state"][0]
        fake.answers["get_file_metadata"] = about({"f1": ("Budget", SHEET)})
        bad = {"code": "c", "state": state, "file_ids": ["../x"]}
        assert client.post("/api/v1/connections/google-files/finish", headers=headers, json=bad).status_code == 400
        good = client.post("/api/v1/connections/google-files/finish", headers=headers, json={**bad, "file_ids": ["f1"]})
        assert good.json()["added"] == 1
        changed = client.patch("/api/v1/connections/google-files/f1", headers=headers, json={"bots": ["main", "b"]})
        assert changed.json()["files"][0]["bots"] == ["main", "b"]
        assert client.patch("/api/v1/connections/google-files/nope", headers=headers, json={"bots": []}).status_code == 404
        assert client.delete("/api/v1/connections/google-files/f1", headers=headers).json()["files"] == []
        assert client.delete("/api/v1/connections/google-files", headers=headers).status_code == 200


@pytest.mark.asyncio
async def test_real_sql() -> None:
    if not (url := os.environ.get("JARVIS_TEST_DATABASE_URL")):
        pytest.skip("needs JARVIS_TEST_DATABASE_URL")
    from jarvis_ai.db.migrate import run_migrations
    from jarvis_ai.db.pool import create_pool

    pool = await create_pool(url)
    try:
        await run_migrations(pool)
        store, user = GoogleRepository(pool, "google_file_connections"), f"files-{uuid4()}"
        await store.save(GoogleConnection(user, "", "", (DRIVE_FILE,), "enc"))
        await store.mark_expired(user, "enc")
        assert (await store.get(user)).status == "expired" and await GoogleRepository(pool).get(user) is None
        file = PickedFile(user, "f1", "Budget", SHEET, "https://docs/f1", ("main",))
        await store.save_file(file)
        await store.save_file(replace(file, bots=("main", "b")))
        assert await store.list_files(user) == [replace(file, bots=("main", "b"))]
        assert await store.remove_file(user, "f1") and not await store.remove_file(user, "f1")
        await store.save_file(file)
        await store.delete_files(user)
        await store.delete(user)
        assert await store.list_files(user) == [] and await store.get(user) is None
    finally:
        await pool.close()
