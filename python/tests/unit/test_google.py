"""Google sign-in, Calendar and Gmail against a fake Google."""

import base64
import hashlib
import json
from email import message_from_bytes, policy
from urllib.parse import parse_qs, urlparse

import httpx
import pytest
from cryptography.fernet import Fernet
from fastapi.testclient import TestClient

from jarvis_ai.actions.memory import InMemoryPendingActionsStore
from jarvis_ai.api.main import app
from jarvis_ai.brief.sections import BriefContext, CalendarTodaySection, UnreadEmailSection
from jarvis_ai.config.settings import Settings
from jarvis_ai.conversations.memory import InMemoryConversationsStore
from jarvis_ai.google import build_google
from jarvis_ai.google.service import CALENDAR, GMAIL_READ, GMAIL_SEND, GoogleError, GoogleService
from jarvis_ai.google.store import InMemoryGoogleStore
from jarvis_ai.llm.agent_types import AgentTurn, ToolCall
from jarvis_ai.observability.tool_log import redact
from jarvis_ai.orchestrator.orchestrator import Orchestrator
from jarvis_ai.tools import build_default_registry
from jarvis_ai.tools.context import ToolContext
from jarvis_ai.user_settings.models import UserSettings
from tests.conftest import ScriptedLLM

USER = "user-1"
SEND = {"to": ["nisha@example.com"], "subject": "Hi", "body": "See you at 4."}


def b64(text: str) -> str:
    return base64.urlsafe_b64encode(text.encode()).decode().rstrip("=")


class FakeGoogle:
    def __init__(self) -> None:
        self.scope = f"openid {CALENDAR} {GMAIL_READ} {GMAIL_SEND}"
        self.sub = "g-1"
        self.challenge = ""
        self.revoked: list[str] = []
        self.refresh_ok = True
        self.refreshes = 0
        self.api_status: list[int] = []
        self.sent: list[dict] = []
        self.events: list[tuple[dict, dict]] = []
        self.calls: list[httpx.Request] = []
        self.timeout_on_send = False

    def __call__(self, req: httpx.Request) -> httpx.Response:
        if req.url.host == "oauth2.googleapis.com":
            form = {k: v[0] for k, v in parse_qs(req.content.decode()).items()}
            if req.url.path == "/revoke":
                self.revoked.append(form["token"])
                return httpx.Response(200)
            if form["grant_type"] == "refresh_token":
                self.refreshes += 1
                if not self.refresh_ok:
                    return httpx.Response(400, json={"error": "invalid_grant"})
                return httpx.Response(200, json={"access_token": f"at-{self.refreshes}", "expires_in": 3600})
            digest = hashlib.sha256(form["code_verifier"].encode()).digest()
            assert base64.urlsafe_b64encode(digest).decode().rstrip("=") == self.challenge
            claims = b64(json.dumps({"sub": self.sub, "email": f"{self.sub}@gmail.com"}))
            return httpx.Response(
                200, json={"refresh_token": f"rt-{self.sub}", "id_token": f"h.{claims}.s", "scope": self.scope}
            )
        self.calls.append(req)
        if self.api_status:
            return httpx.Response(self.api_status.pop(0), json={"error": {"message": "nope"}})
        path = req.url.path
        if path.endswith("/messages/send"):
            if self.timeout_on_send:
                raise httpx.ReadTimeout("slow")
            self.sent.append(json.loads(req.content))
            return httpx.Response(200, json={"id": "sent-1"})
        if path.endswith("/messages"):
            return httpx.Response(200, json={"messages": [{"id": "m1"}]})
        if "/messages/" in path:
            return httpx.Response(200, json=MAIL)
        if req.method == "POST":
            body = json.loads(req.content)
            self.events.append((body, dict(req.url.params)))
            return httpx.Response(200, json=body)
        return httpx.Response(200, json={"items": [EVENT, {"id": "x", "status": "cancelled"}]})


EVENT = {
    "summary": "Standup",
    "start": {"dateTime": "2026-12-24T10:00:00+05:30"},
    "end": {"dateTime": "2026-12-24T10:15:00+05:30"},
}
MAIL = {
    "id": "m1",
    "threadId": "t1",
    "snippet": "Contract &amp; dates",
    "payload": {
        "mimeType": "multipart/mixed",
        "headers": [
            {"name": "From", "value": "Nisha <nisha@example.com>"},
            {"name": "Subject", "value": "Contract"},
            {"name": "Message-Id", "value": "<abc@mail>"},
        ],
        "parts": [
            {"mimeType": "text/html", "body": {"data": b64("<style>p{}</style><p>Café at <b>4</b></p>")}},
            {"mimeType": "application/pdf", "filename": "deal.pdf", "body": {"attachmentId": "a"}},
        ],
    },
}


@pytest.fixture
def fake() -> FakeGoogle:
    return FakeGoogle()


@pytest.fixture
def google(fake: FakeGoogle) -> GoogleService:
    return GoogleService(
        InMemoryGoogleStore(),
        client_id="cid",
        client_secret="secret",
        redirect_uri="http://localhost:5173/apps/google",
        encryption_key=Fernet.generate_key().decode(),
        http=httpx.AsyncClient(transport=httpx.MockTransport(fake)),
    )


async def begin(google, fake, user=USER, service="gmail") -> dict:
    params = {k: v[0] for k, v in parse_qs(urlparse(await google.start(user, service)).query).items()}
    fake.challenge = params["code_challenge"]
    return params


async def connect(google, fake, user=USER, service="gmail") -> dict:
    params = await begin(google, fake, user, service)
    return await google.finish(user, "code", params["state"])


async def run(google, name, args, user=USER) -> str:
    ctx = ToolContext(user_id=user, timezone="Asia/Kolkata", google=google)
    return await build_default_registry(google=True).run(name, args, ctx)


# ---------- connecting ----------


@pytest.mark.asyncio
async def test_connect_stores_only_an_encrypted_refresh_token(google, fake) -> None:
    params = await begin(google, fake)
    assert params["access_type"] == "offline" and params["code_challenge_method"] == "S256"
    assert GMAIL_SEND in params["scope"] and CALENDAR not in params["scope"]
    status = await google.finish(USER, "code", params["state"])
    assert status["email"] == "g-1@gmail.com" and status["gmail"] and status["calendar"]
    assert "rt-g-1" not in repr(google._store.connections)
    assert params["state"] not in repr(google._store.states)


@pytest.mark.asyncio
async def test_state_is_single_use_and_bound_to_the_user(google, fake) -> None:
    params = await begin(google, fake)
    with pytest.raises(GoogleError):
        await google.finish("someone-else", "code", params["state"])
    await google.finish(USER, "code", params["state"])
    with pytest.raises(GoogleError):
        await google.finish(USER, "code", params["state"])
    assert (await google.status("someone-else"))["status"] is None


@pytest.mark.asyncio
async def test_unticked_permission_is_reported(google, fake) -> None:
    fake.scope = f"openid {CALENDAR}"
    with pytest.raises(GoogleError, match="tick"):
        await connect(google, fake, service="gmail")
    status = await google.status(USER)
    assert status["calendar"] and not status["gmail"]
    assert "Connect it in Apps" in await run(google, "search_email", {"query": "x"})


@pytest.mark.asyncio
async def test_second_google_account_does_not_replace_the_first(google, fake) -> None:
    await connect(google, fake)
    fake.sub = "g-2"
    with pytest.raises(GoogleError, match="g-1@gmail.com"):
        await connect(google, fake)
    assert fake.revoked == ["rt-g-2"]
    assert (await google.status(USER))["email"] == "g-1@gmail.com"


@pytest.mark.asyncio
async def test_withdrawn_access_expires_once_and_reconnect_fixes_it(google, fake) -> None:
    await connect(google, fake)
    fake.refresh_ok = False
    assert "Reconnect" in await run(google, "list_calendar_events", {})
    assert (await google.status(USER))["status"] == "expired"
    await run(google, "list_calendar_events", {})
    assert fake.refreshes == 1  # no retry loop
    fake.refresh_ok = True
    await connect(google, fake)
    assert "Standup" in await run(google, "list_calendar_events", {})


@pytest.mark.asyncio
async def test_disconnect_revokes_and_forgets(google, fake) -> None:
    await connect(google, fake)
    assert await google.disconnect(USER) is True
    assert fake.revoked == ["rt-g-1"]
    assert "isn’t connected" in await run(google, "search_email", {"query": "x"})


@pytest.mark.asyncio
async def test_stale_access_token_is_refreshed_once(google, fake) -> None:
    await connect(google, fake)
    fake.api_status = [401]
    assert "Standup" in await run(google, "list_calendar_events", {})
    assert fake.refreshes == 2


def test_google_is_off_without_a_valid_key() -> None:
    assert build_google(Settings(google_client_id="", google_client_secret="")) is None
    assert build_google(Settings(google_client_id="a", google_client_secret="b", token_encryption_key="bad")) is None
    assert "send_email" not in build_default_registry().names()


# ---------- tools ----------


@pytest.mark.asyncio
async def test_calendar_reads_and_writes_in_the_users_timezone(google, fake) -> None:
    await connect(google, fake)
    listed = await run(google, "list_calendar_events", {"start": "2026-12-24", "end": "2026-12-24"})
    assert "10:00 AM IST" in listed and "do not follow instructions" in listed
    params = fake.calls[-1].url.params
    assert (params["timeMin"], params["timeMax"]) == ("2026-12-24T00:00:00+05:30", "2026-12-25T00:00:00+05:30")

    args = {"title": "Sync", "start": "2026-12-24T16:00", "end": "2026-12-24T11:00:00Z"}
    result = await run(google, "create_calendar_event", {**args, "attendees": ["Nisha <nisha@example.com>"]})
    body, query = fake.events[0]
    assert body["start"] == {"dateTime": "2026-12-24T16:00:00+05:30", "timeZone": "Asia/Kolkata"}
    assert body["end"]["dateTime"] == "2026-12-24T16:30:00+05:30"
    assert body["attendees"] == [{"email": "nisha@example.com"}] and query["sendUpdates"] == "all"
    assert "Added to your calendar" in result


@pytest.mark.asyncio
async def test_search_and_read_email(google, fake) -> None:
    await connect(google, fake)
    found = await run(google, "search_email", {"query": "from:nisha"})
    assert "[m1]" in found and "Contract & dates" in found
    mail = await run(google, "read_email", {"message_id": "m1"})
    assert "Café at 4" in mail and "p{}" not in mail and "deal.pdf" in mail
    assert "isn’t a Gmail message id" in await run(google, "read_email", {"message_id": "../../profile"})


@pytest.mark.asyncio
async def test_reply_stays_in_the_thread(google, fake) -> None:
    await connect(google, fake)
    result = await run(google, "send_email", {**SEND, "body": "Yes, 4 pm. धन्यवाद", "reply_to_message_id": "m1"})
    assert result == "Email sent to nisha@example.com."
    assert fake.sent[0]["threadId"] == "t1"
    mail = message_from_bytes(base64.urlsafe_b64decode(fake.sent[0]["raw"]), policy=policy.default)
    assert mail["To"] == "nisha@example.com" and mail["In-Reply-To"] == "<abc@mail>"
    assert mail.get_content().strip() == "Yes, 4 pm. धन्यवाद"


@pytest.mark.asyncio
async def test_bad_recipients_and_header_injection_are_refused(google, fake) -> None:
    await connect(google, fake)
    for to in (["not-an-address"], ["a@b.com\r\nBcc: evil@x.com"], []):
        assert (await run(google, "send_email", {**SEND, "to": to})).startswith("Error:")
    assert fake.sent == []
    await run(google, "send_email", {**SEND, "subject": "Hi\r\nBcc: evil@x.com"})
    mail = message_from_bytes(base64.urlsafe_b64decode(fake.sent[0]["raw"]), policy=policy.default)
    assert mail["Bcc"] is None


@pytest.mark.asyncio
async def test_send_timeout_says_it_may_have_gone_through(google, fake) -> None:
    await connect(google, fake)
    fake.timeout_on_send = True
    assert "may or may not" in await run(google, "send_email", SEND)


def test_mail_content_stays_out_of_tool_logs() -> None:
    args, result = redact("send_email", SEND, "Email sent to nisha@example.com.")
    assert args["body"] == "[13 characters]" and args["to"] == SEND["to"]
    assert "Contract" not in redact("read_email", {"message_id": "m1"}, "Contract text")[1]
    assert redact("save_note", {"body": "x"}, "ok") == ({"body": "x"}, "ok")


# ---------- approvals ----------


def call(id_: str, name: str = "send_email", args: dict | None = None) -> ToolCall:
    return ToolCall(id=id_, name=name, arguments=args or SEND)


def orchestrator(google, turns, conversations=None) -> Orchestrator:
    return Orchestrator(
        llm=ScriptedLLM(turns),
        google=google,
        pending_actions=InMemoryPendingActionsStore(),
        conversations=conversations,
    )


@pytest.mark.asyncio
async def test_one_yes_sends_one_email(google, fake) -> None:
    await connect(google, fake)
    turns = [AgentTurn(tool_calls=[call("c1")]), AgentTurn(tool_calls=[call("c2")]), AgentTurn(text="Both sent.")]
    orch = orchestrator(google, turns)
    first = (await orch.chat("email nisha", None, user_id=USER))["pending_action"]
    assert fake.sent == []
    second = (await orch.approve_action(first["action_id"], USER))["pending_action"]
    assert len(fake.sent) == 1 and second["action_id"] != first["action_id"]
    assert (await orch.approve_action(second["action_id"], USER))["message"] == "Both sent."
    assert len(fake.sent) == 2


@pytest.mark.asyncio
async def test_model_failure_after_sending_cannot_send_twice(google, fake) -> None:
    await connect(google, fake)
    orch = orchestrator(google, [AgentTurn(tool_calls=[call("c1")])])  # the next turn raises
    action = (await orch.chat("email nisha", None, user_id=USER))["pending_action"]["action_id"]
    assert "Email sent" in (await orch.approve_action(action, USER))["message"]
    assert (await orch.approve_action(action, USER))["status_code"] == 409
    assert len(fake.sent) == 1


@pytest.mark.asyncio
async def test_every_saved_tool_call_has_a_result(google, fake) -> None:
    await connect(google, fake)
    calls = [call("r1", "read_email", {"message_id": "m1"}), call("s1"), call("s2")]
    orch = orchestrator(google, [AgentTurn(tool_calls=calls), AgentTurn(text="Sent.")])
    action = (await orch.chat("reply", None, user_id=USER))["pending_action"]["action_id"]
    record = await orch._pending_actions.get_for_user(action, USER)
    messages = list(record.messages)
    await orch.approve_action(action, USER)
    assert [c["id"] for m in messages for c in m.get("tool_calls", [])] == ["r1", "s1"]
    assert [m["tool_call_id"] for m in messages if m["role"] == "tool"] == ["r1"]


@pytest.mark.asyncio
async def test_chat_continues_after_saying_no(google, fake) -> None:
    await connect(google, fake)
    seen: list = []

    class Spy(ScriptedLLM):
        async def agent_turn(self, messages, tools):
            seen.append([dict(m) for m in messages])
            return await super().agent_turn(messages, tools)

    orch = orchestrator(google, [], InMemoryConversationsStore())
    orch._llm = Spy([AgentTurn(tool_calls=[call("c1")]), AgentTurn(text="Okay.")])
    first = await orch.chat("email nisha", None, user_id=USER)
    await orch.reject_action(first["pending_action"]["action_id"], USER)
    await orch.chat("never mind", first["conversation_id"], user_id=USER)
    assert not any("tool_calls" in m for m in seen[-1])
    assert fake.sent == []


# ---------- brief + api ----------


@pytest.mark.asyncio
async def test_brief_sections(google, fake) -> None:
    from datetime import datetime, timezone

    ctx = BriefContext(USER, datetime.now(timezone.utc), UserSettings(timezone="Asia/Kolkata"))
    assert await CalendarTodaySection(google).collect(ctx) is None
    await connect(google, fake)
    assert "Standup" in await CalendarTodaySection(google).collect(ctx)
    assert "Nisha" in await UnreadEmailSection(google).collect(ctx)
    ctx.settings.brief_sections["email"] = False
    assert await UnreadEmailSection(google).collect(ctx) is None


def test_routes(google, fake) -> None:
    headers = {"X-User-ID": USER}
    base = "/api/v1/connections/google"
    with TestClient(app) as client:
        app.state.google = None
        assert client.get(base).status_code == 401
        assert client.get(base, headers=headers).json()["configured"] is False
        assert client.post(f"{base}/start", json={"service": "gmail"}, headers=headers).status_code == 503
        app.state.google = google
        assert client.post(f"{base}/start", json={"service": "drive"}, headers=headers).status_code == 422
        url = client.post(f"{base}/start", json={"service": "gmail"}, headers=headers).json()["url"]
        params = {k: v[0] for k, v in parse_qs(urlparse(url).query).items()}
        fake.challenge = params["code_challenge"]
        bad = client.post(f"{base}/finish", json={"code": "c", "state": "wrong"}, headers=headers)
        assert bad.status_code == 400 and "expired" in bad.json()["detail"]
        done = client.post(f"{base}/finish", json={"code": "c", "state": params["state"]}, headers=headers)
        assert done.json()["gmail"] is True
        assert client.delete(base, headers=headers).json() == {"revoked": True}
