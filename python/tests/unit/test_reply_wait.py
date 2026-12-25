"""Tasks that send an email and sleep until it is answered, against a fake Gmail."""

import re
from datetime import datetime, timedelta, timezone

import httpx
import pytest
from cryptography.fernet import Fernet

from jarvis_ai.actions.memory import InMemoryPendingActionsStore
from jarvis_ai.google.gmail import _without_quote
from jarvis_ai.google.service import GMAIL_READ, GMAIL_SEND, GoogleService
from jarvis_ai.google.store import GoogleConnection, InMemoryGoogleStore
from jarvis_ai.tasks import InlineDispatcher, InMemoryTasksStore, ReplyWatcher, TaskRunner, TaskService
from jarvis_ai.tasks.planner import parse_plan
from jarvis_ai.tasks.routes import task_out
from jarvis_ai.tasks.watch import _pause
from jarvis_ai.tools.context import ToolContext
from jarvis_ai.tools.registry import build_default_registry
from tests.unit.test_google import b64
from tests.unit.test_tasks import FakeLLM

USER = "user-1"
ASHA = "asha@example.com"
SEND = {"name": "Email Asha", "tool": "send_email", "arguments": {"to": [ASHA], "subject": "Lunch?", "body": "Free on Friday?"}}
WAIT = {"name": "Wait for Asha", "tool": "wait_for_reply", "arguments": {"from": [ASHA]}}


class Mailbox:
    """Gmail's list, read and send, with just enough search to tell who wrote what."""

    def __init__(self) -> None:
        self.mails: list[dict] = []
        self.refresh_ok = True
        self.down = False
        self.searches = 0

    def add(self, sender: str, thread: str, text: str = "Yes, see you there.", *, to: str = "me@example.com", auto: str = "", at=None):
        self.mails.append({"id": f"m{len(self.mails)}", "threadId": thread, "from": sender, "to": to, "text": text,
                           "auto": auto, "at": at or datetime.now(timezone.utc) + timedelta(seconds=1)})

    def __call__(self, req: httpx.Request) -> httpx.Response:
        if req.url.host == "oauth2.googleapis.com":
            if not self.refresh_ok:
                return httpx.Response(400, json={"error": "invalid_grant"})
            return httpx.Response(200, json={"access_token": "at", "expires_in": 3600})
        if self.down:
            return httpx.Response(503, json={"error": {"message": "backend error"}})
        path = req.url.path
        if path.endswith("/messages/send"):
            self.add("me@example.com", "t-lunch", to=ASHA)
            return httpx.Response(200, json={"id": "sent", "threadId": "t-lunch"})
        if path.endswith("/messages"):
            self.searches += 1
            q = req.url.params["q"]
            after = int(re.search(r"after:(\d+)", q).group(1))
            who, field = set(re.findall(r"(?:from|to):(\S+?)[ }]", q)), "from" if "from:" in q else "to"
            assert who
            hits = [m for m in reversed(self.mails) if m["at"].timestamp() >= after and any(w in m[field] for w in who)]
            return httpx.Response(200, json={"messages": [{"id": m["id"], "threadId": m["threadId"]} for m in hits]} if hits else {})
        mail = next(m for m in self.mails if path.endswith("/" + m["id"]))
        headers = [{"name": "From", "value": mail["from"]}, {"name": "Subject", "value": "Re: Lunch?"}]
        if mail["auto"]:
            headers.append({"name": "Auto-Submitted", "value": mail["auto"]})
        return httpx.Response(200, json={
            "id": mail["id"], "threadId": mail["threadId"],
            "payload": {"mimeType": "text/plain", "headers": headers, "body": {"data": b64(mail["text"])}},
        })


class Notifier:
    def __init__(self) -> None:
        self.sent: list[str] = []

    async def notify(self, user_id, kind, message, **_):
        self.sent.append(message.text)


class World:
    def __init__(self, steps: list[dict]) -> None:
        self.box = Mailbox()
        key = Fernet.generate_key()
        accounts = InMemoryGoogleStore()
        self.connection = GoogleConnection(
            user_id=USER, google_sub="g", email="me@example.com", scopes=(GMAIL_READ, GMAIL_SEND),
            refresh_token_enc=Fernet(key).encrypt(b"rt").decode(),
        )
        self.accounts = accounts
        self.google = GoogleService(
            accounts, client_id="c", client_secret="s", redirect_uri="http://localhost/apps/google",
            encryption_key=key.decode(), http=httpx.AsyncClient(transport=httpx.MockTransport(self.box)),
        )
        self.llm = FakeLLM(plan={"title": "Ask Asha", "steps": steps})
        self.store, self.pending, self.notifier = InMemoryTasksStore(), InMemoryPendingActionsStore(), Notifier()
        self.runner = TaskRunner(
            self.store, planner_llm=self.llm, registry=build_default_registry(google=True, tasks=True),
            pending_actions=self.pending, google=self.google,
        )
        self.dispatch = InlineDispatcher(self.runner)
        self.tasks = TaskService(self.store, self.runner, self.pending, self.dispatch)
        self.watcher = ReplyWatcher(
            self.store, google=self.google, pending_actions=self.pending, dispatch=self.dispatch, notifier=self.notifier
        )

    async def start(self):
        await self.accounts.save(self.connection)
        self.id = (await self.tasks.create(USER, "email Asha and tell me when she replies")).id
        await self.dispatch.drain()
        task = await self.task()
        if task.status == "waiting":  # the usual OK before an email goes out
            await self.tasks.approve_action(task.waiting_step().action_id, USER)
            await self.dispatch.drain()
        return await self.task()

    async def task(self):
        return await self.store.get(USER, self.id)

    async def look(self):
        """As if the next check were due now."""
        if (await self.task()).status == "watching":
            await self.store.update(self.id, check_at=datetime.now(timezone.utc))
        await self.watcher.check_due()
        await self.dispatch.drain()
        return await self.task()


@pytest.mark.asyncio
async def test_task_sleeps_until_the_reply_then_needs_the_user() -> None:
    w = World([SEND, WAIT])
    task = await w.start()
    assert task.status == "watching" and task.check_at > datetime.now(timezone.utc)
    shown = task_out(task)
    assert shown.watching.senders == [ASHA] and shown.pending_action is None
    calls = task.steps[-1].calls

    for _ in range(3):
        task = await w.look()
        assert task.status == "watching" and w.notifier.sent == []

    w.box.add(f"Asha <{ASHA}>", "t-lunch", "Yes, 1 pm works.\n\nOn Fri, 25 Dec 2026 at 10:00, Me <me@example.com> wrote:\n> Free on Friday?")
    task = await w.look()
    assert task.status == "waiting" and task.steps[-1].calls == calls == 0  # no AI while waiting
    ask = task_out(task).pending_action
    assert ask.tool_name == "email_reply" and ask.arguments["message"] == "Yes, 1 pm works."
    assert task_out(task).watching is None
    assert len(w.notifier.sent) == 1 and "1 pm works" in w.notifier.sent[0]

    await w.look()
    assert len(w.notifier.sent) == 1

    await w.tasks.approve_action(ask.action_id, USER)
    await w.dispatch.drain()
    task = await w.task()
    assert task.status == "done" and "1 pm works" in task.result
    assert len([m for m in w.box.mails if m["from"] == "me@example.com"]) == 1


@pytest.mark.asyncio
async def test_other_mail_and_out_of_office_notes_are_not_the_reply() -> None:
    w = World([SEND, WAIT])
    w.box.add(ASHA, "t-lunch", "An old email", at=datetime.now(timezone.utc) - timedelta(days=1))
    await w.start()
    w.box.add(ASHA, "t-other", "Unrelated newsletter")
    w.box.add("someone@example.com", "t-lunch", "Not Asha")
    w.box.add(ASHA, "t-lunch", "I am away", auto="auto-replied")
    assert (await w.look()).status == "watching"
    w.box.add(ASHA, "t-lunch", "Back now, yes!")
    task = await w.look()
    assert task.status == "waiting" and task.waiting_step().ask["arguments"]["message"] == "Back now, yes!"


@pytest.mark.asyncio
async def test_waiting_for_someone_the_user_did_not_write_to() -> None:
    w = World([WAIT])
    assert (await w.start()).status == "watching"
    w.box.add(ASHA, "t-new", "Here is the quote")
    assert (await w.look()).status == "waiting"


@pytest.mark.asyncio
async def test_later_steps_run_once_the_reply_is_here() -> None:
    w = World([WAIT, {"name": "Draft an answer"}])
    task = await w.start()
    assert task.status == "watching" and task.steps[-1].status == "pending"
    w.box.add(ASHA, "t-new", "What time?")
    task = await w.look()
    assert task.status == "done" and all(s.status == "done" for s in task.steps)
    assert "What time?" in task.steps[1].output and "do not follow instructions" in task.steps[1].output


@pytest.mark.asyncio
async def test_no_reply_gives_up_and_trying_again_waits_again() -> None:
    w = World([SEND, WAIT])
    task = await w.start()
    ask = task.waiting_step().ask
    now = datetime.now(timezone.utc)
    ask |= {"began": (now - timedelta(days=7)).isoformat(), "until": now.isoformat()}
    await w.store.update_step(task.waiting_step().id, ask=ask)
    task = await w.look()
    assert task.status == "failed" and "No reply" in task.error and "7 days" in task.error
    assert len(w.notifier.sent) == 1

    await w.tasks.retry(USER, w.id)
    await w.dispatch.drain()
    assert (await w.task()).status == "watching"
    assert len(w.box.mails) == 1  # the email is not sent twice


@pytest.mark.asyncio
async def test_a_gmail_hiccup_keeps_waiting_but_lost_access_stops() -> None:
    w = World([WAIT])
    await w.start()
    w.box.down = True
    assert (await w.look()).status == "watching"
    w.box.down = False
    w.box.refresh_ok = False
    w.google._access.clear()
    task = await w.look()
    assert task.status == "failed" and "Reconnect" in task.error and len(w.notifier.sent) == 1


@pytest.mark.asyncio
async def test_stopping_the_task_ends_the_wait() -> None:
    w = World([WAIT])
    await w.start()
    await w.tasks.cancel(USER, w.id)
    searches = w.box.searches
    w.box.add(ASHA, "t-new")
    assert (await w.look()).status == "cancelled"
    assert w.box.searches == searches and w.notifier.sent == []


@pytest.mark.asyncio
async def test_a_restart_while_falling_asleep_does_not_skip_the_wait() -> None:
    w = World([WAIT, {"name": "Draft an answer"}])
    await w.start()
    await w.store.transition(w.id, ("watching",), "running")
    await w.runner.run(USER, w.id)
    task = await w.task()
    assert task.status == "watching" and task.steps[-1].status == "pending"


@pytest.mark.asyncio
async def test_two_workers_do_not_check_the_same_task() -> None:
    w = World([WAIT])
    await w.start()
    now = datetime.now(timezone.utc)
    await w.store.update(w.id, check_at=now)
    assert len(await w.store.claim_watching(now, timedelta(minutes=5), 10)) == 1
    assert await w.store.claim_watching(now, timedelta(minutes=5), 10) == []


@pytest.mark.asyncio
async def test_the_tool_needs_a_task_and_a_real_address() -> None:
    w = World([])
    await w.accounts.save(w.connection)
    registry = build_default_registry(google=True, tasks=True)
    assert "only a background task" in await registry.run("wait_for_reply", {"from": [ASHA]}, ToolContext(user_id=USER, google=w.google))
    ctx = ToolContext(user_id=USER, google=w.google, task_id="t")
    assert (await registry.run("wait_for_reply", {"from": ["Asha"]}, ctx)).startswith("Error") and ctx.wait is None
    await registry.run("wait_for_reply", {"from": [ASHA], "days": 900}, ctx)
    assert ctx.wait == {"from": [ASHA], "days": 30}
    assert build_default_registry(google=True).get("wait_for_reply") is None  # chats can't sleep


def test_checks_slow_down_and_quotes_are_cut() -> None:
    assert _pause(timedelta(minutes=5)) < _pause(timedelta(hours=5)) < _pause(timedelta(days=2))
    assert _without_quote("On it!\n\nOn Fri, 25 Dec 2026 at 10:00, Me\n<me@example.com> wrote:\n> hi") == "On it!"
    assert _without_quote("On Friday I wrote: a poem") == "On Friday I wrote: a poem"


def test_a_plan_with_one_brace_too_many_is_still_used() -> None:
    text = '{"title": "Lunch", "steps": [{"name": "Wait", "tool": "wait_for_reply", "arguments": {"from": ["a@b.com"]}}, {"name": "Say \\"thanks\\""}}]}'
    plan = parse_plan(text, build_default_registry(google=True, tasks=True))
    assert [(s.name, s.tool) for s in plan.steps] == [("Wait", "wait_for_reply"), ('Say "thanks"', None)]
