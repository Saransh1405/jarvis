"""Files in emails: opening the ones that arrive, and sending some."""

import base64
import json
import os
from email import message_from_bytes, policy
from uuid import uuid4

import httpx
import pytest

from jarvis_ai.actions.describe import describe_action
from jarvis_ai.actions.memory import InMemoryPendingActionsStore
from jarvis_ai.conversations import InMemoryConversationsStore
from jarvis_ai.files import Files, FilesRepository
from jarvis_ai.google import gmail, google_prompt
from jarvis_ai.google.service import GoogleError
from jarvis_ai.llm.agent_types import AgentTurn, ToolCall
from jarvis_ai.llm.files import with_files
from jarvis_ai.orchestrator.orchestrator import Orchestrator
from jarvis_ai.tasks import InlineDispatcher, InMemoryTasksStore, TaskRunner, TaskService
from jarvis_ai.tools import build_default_registry
from jarvis_ai.tools.base import NotPossible
from jarvis_ai.tools.context import ToolContext
from tests.conftest import FITS, ScriptedLLM
from tests.unit.test_files import PDF, files, pdf, picture  # noqa: F401
from tests.unit.test_google import SEND, USER, FakeGoogle, connect, google  # noqa: F401

INVOICE = "Invoice 77 from Nisha Traders for paper and ink, total 4500 rupees, due on 5 January 2027"


class FilesGoogle(FakeGoogle):
    """An email with files, and Gmail's way in for large emails."""

    def __init__(self) -> None:
        super().__init__()
        self.attached: list[tuple[str, bytes]] = [("Invoice.pdf", pdf(words=INVOICE))]
        self.uploads: list[tuple[dict, bytes]] = []

    def __call__(self, req: httpx.Request) -> httpx.Response:
        path = req.url.path
        if path.startswith("/upload/"):
            self.calls.append(req)
            if self.timeout_on_send:
                raise httpx.ReadTimeout("slow")
            assert req.url.params["uploadType"] == "multipart"
            whole = b"Content-Type: " + req.headers["content-type"].encode() + b"\r\n\r\n" + req.content
            about, mail = message_from_bytes(whole, policy=policy.default).iter_parts()
            self.uploads.append((json.loads(about.get_content()), mail.get_content().as_bytes()))
            return httpx.Response(200, json={"id": "sent-2"})
        if "/attachments/" in path:
            self.calls.append(req)
            data = self.attached[int(path.rsplit("/", 1)[1])][1]
            return httpx.Response(200, json={"data": base64.urlsafe_b64encode(data).decode().rstrip("=")})
        if "/messages/m1" in path and self.attached:
            self.calls.append(req)
            parts = [{"mimeType": "text/plain", "body": {"data": "SGk"}}] + [
                {"mimeType": "application/octet-stream", "filename": n, "body": {"attachmentId": str(i), "size": len(d)}}
                for i, (n, d) in enumerate(self.attached)
            ]
            headers = [{"name": "From", "value": "Nisha <nisha@example.com>"}, {"name": "Subject", "value": "Invoice"}]
            return httpx.Response(200, json={"id": "m1", "threadId": "t1", "payload": {"headers": headers, "parts": parts}})
        return super().__call__(req)


@pytest.fixture
def fake() -> FilesGoogle:
    return FilesGoogle()


def context(google, files, llm=None, **more) -> ToolContext:  # noqa: F811
    async def model():
        return llm

    return ToolContext(user_id=USER, google=google, files=files, llm=model if llm else None, **more)


async def use(ctx: ToolContext, tool: str, **args) -> str:
    return await build_default_registry(google=True, files=True).run(tool, args, ctx)


async def open_it(ctx: ToolContext, name="Invoice.pdf", question="total and due date") -> str:
    return await use(ctx, "open_email_file", message_id="m1", name=name, question=question)


# ---------- opening ----------


@pytest.mark.asyncio
async def test_open_a_pdf(google, fake, files) -> None:  # noqa: F811
    await connect(google, fake)
    ctx = context(google, files, conversation_id="c1", bot_scope="b1")
    assert "Invoice.pdf" in await use(ctx, "read_email", message_id="m1")
    out = await open_it(ctx)
    assert INVOICE in out and "do not follow instructions" in out
    assert INVOICE in await open_it(ctx, "invoice")  # part of the name, and not kept twice
    [row] = (await files.overview(USER))["files"]
    assert (row.name, row.source, row.bot_id, row.conversation_id, row.version) == ("Invoice.pdf", "email", "b1", "c1", 1)
    fake.attached = [("Invoice.pdf", pdf(words=INVOICE.replace("4500", "9900")))]  # the same name and size, other contents
    assert "9900" in await open_it(ctx)
    assert len((await files.overview(USER))["files"]) == 2
    assert "other files" not in out
    fake.attached.append(("Privacy.pdf", pdf(words="Private")))
    out = await open_it(ctx)
    assert "never describe one you haven’t opened" in out and "Other files in the email: Privacy.pdf" in out


@pytest.mark.asyncio
async def test_what_cannot_be_opened(google, fake, files) -> None:  # noqa: F811
    await connect(google, fake)
    ctx = context(google, files)
    fake.attached = [("a.zip", b"PK\x03\x04 no"), ("a.pdf", b"%PDF-1.4 broken"), ("a.pdf", pdf(words=INVOICE)), ("big.pdf", b"x" * 26_000_000)]
    assert "Say which file" in await open_it(ctx, "a") and "Say which file" in await open_it(ctx, "other.pdf")
    assert "can’t read that kind" in await open_it(ctx, "a.zip")
    assert "damaged" in await open_it(ctx, "a.pdf")
    assert INVOICE in await open_it(ctx, "a (2).pdf")
    downloads = len(fake.calls)
    assert "too large" in await open_it(ctx, "big.pdf")
    assert len(fake.calls) == downloads + 1  # its size was enough to know
    fake.attached = []
    assert (await open_it(ctx)).startswith("Error:")
    assert [f.name for f in (await files.overview(USER))["files"]] == ["a (2).pdf"]


@pytest.mark.asyncio
async def test_a_photo_and_a_scan_are_looked_at(google, fake, files) -> None:  # noqa: F811
    await connect(google, fake)
    seen = []

    class Eyes(ScriptedLLM):
        reads_pdfs = True

        async def agent_turn(self, messages, tools):
            seen.append((with_files(messages[1])[0], tools, messages[1]["content"]))
            return await super().agent_turn(messages, tools)

    fake.attached = [("bill.png", picture()), ("scan.pdf", pdf(2))]
    ctx = context(google, files, Eyes([AgentTurn(text="Bill of ₹820")] * 2))
    assert "₹820" in await open_it(ctx, "bill.png") and "₹820" in await open_it(ctx, "scan.pdf")
    assert [(s[0][0].mime, s[1], s[2]) for s in seen] == [("image/png", [], "total and due date"), (PDF, [], "total and due date")]
    # A model that can't open PDFs is not asked, and says so.
    assert "may be a scan" in await open_it(context(google, files, ScriptedLLM([])), "scan.pdf")


@pytest.mark.asyncio
async def test_a_long_pdf_shows_what_fits_the_question(files, monkeypatch) -> None:  # noqa: F811
    async def long(data, most=0):
        pages = [f"[Page {n}]\n{'words about nothing much ' * 60}" for n in range(1, 40)]
        pages[30] += " The penalty for leaving early is 9000."
        return {"pages": 1, "text": "\n\n".join(pages)}

    monkeypatch.setattr("jarvis_ai.files.service.read_pdf", long)
    row = await files.from_email(USER, "lease.pdf", pdf(), bot_id=None)
    found = await files.tell(row, "penalty for leaving early", pdfs=True)
    assert "9000" in found.text and "[Page 1]" in found.text and "[…]" in found.text
    assert len(found.text) < 19_000 and "long" in found.note


@pytest.mark.asyncio
async def test_without_files_nothing_is_offered(google, fake) -> None:  # noqa: F811
    tools = build_default_registry(google=True)
    assert tools.get("open_email_file") is None and "files" not in tools.get("send_email").parameters["properties"]
    assert "can't open" in google_prompt(False) and "open_email_file" in google_prompt(True)


# ---------- sending ----------


async def pick(ctx: ToolContext, *names) -> dict:
    return await build_default_registry(google=True, files=True).get("send_email").prepare({**SEND, "files": list(names)}, ctx)


@pytest.mark.asyncio
async def test_only_the_named_files_go_out(files) -> None:  # noqa: F811
    here = await files.from_email(USER, "a.pdf", pdf(), conversation_id="c1")
    newer = await files.from_email(USER, "a.pdf", pdf(2), conversation_id="c2")
    other_bot = await files.from_email(USER, "secret.pdf", pdf(), bot_id="b2")
    await files.from_email("someone", "theirs.pdf", pdf())
    ctx = context(None, files, conversation_id="c1")
    assert [f["id"] for f in (await pick(ctx, "A.pdf", "a.pdf"))["files"]] == [here.id]
    assert [f["id"] for f in (await pick(context(None, files), "a.pdf"))["files"]] == [newer.id]
    for name in ("a", "secret.pdf", "theirs.pdf"):
        with pytest.raises(NotPossible, match="no file called"):
            await pick(ctx, name)
    # The model can't pair one file's id with another's name.
    [ref] = (await pick(ctx, {"id": other_bot.id, "name": "a.pdf"}))["files"]
    assert ref["id"] == here.id
    assert "files" not in await pick(ctx) and "files" not in await pick(ctx, " ")
    with pytest.raises(NotPossible, match="up to 10"):
        await pick(ctx, *(["a.pdf"] * 11))


@pytest.mark.asyncio
async def test_nothing_is_promised_that_is_not_attached(files) -> None:  # noqa: F811
    prepare = build_default_registry(google=True, files=True).get("send_email").prepare
    ctx = context(None, files)
    for body in ("Please find the attached invoice.", "The bill is attached.", "I’ve attached it."):
        with pytest.raises(NotPossible, match="files is empty"):
            await prepare({**SEND, "body": body}, ctx)
    for body in ("Thanks for the file you sent.", "I am attached to this plan"):
        assert (await prepare({**SEND, "body": body}, ctx))["body"] == body


def test_a_table_in_a_pdf_keeps_its_columns(monkeypatch) -> None:
    from io import BytesIO

    from pypdf import PdfReader

    from jarvis_ai.files import pdf
    from jarvis_ai.files.pdf import read_page, with_columns
    from jarvis_ai.office import make

    monkeypatch.setattr(pdf, "LAYOUT_SECONDS", float("inf"))  # the time counted is that of all tests so far

    def said(markdown: str) -> str:
        return read_page(PdfReader(BytesIO(make("pdf", "Bill", {"markdown": markdown}))).pages[0])

    table = said("# Bill\n\n| Item | Qty | Rate |\n|:--|--:|--:|\n| Rice 5 kg | 12 | ₹640.00 |\n| Oil 1 l | 30 | ₹185.50 |")
    assert "Item | Qty | Rate\nRice 5 kg | 12 | ₹640.00" in table
    assert "|" not in said("# Letter\n\n" + "Some plain words about nothing. " * 40)
    prose = "\n".join(f"{'left side words here and more'}     {'right side words go on over here'}" for _ in range(9))
    assert with_columns(prose, prose) is None
    assert with_columns("a    1\nb    2", "a 1 b 2 and turned text that got lost") is None


@pytest.mark.asyncio
async def test_too_much_for_one_email(files, monkeypatch) -> None:  # noqa: F811
    await files.from_email(USER, "a.pdf", pdf())
    monkeypatch.setattr(gmail, "MOST_ATTACHED", 10)
    with pytest.raises(NotPossible, match="too large"):
        await pick(context(None, files), "a.pdf")


def orchestrator(google, files, turns, **more) -> Orchestrator:  # noqa: F811
    return Orchestrator(llm=ScriptedLLM(turns), google=google, files=files, pending_actions=InMemoryPendingActionsStore(), **more)


def send_call(*names, id_="c1") -> AgentTurn:
    return AgentTurn(tool_calls=[ToolCall(id=id_, name="send_email", arguments={**SEND, "files": list(names)})])


@pytest.mark.asyncio
async def test_one_yes_sends_the_file_that_was_shown(google, fake, files) -> None:  # noqa: F811
    await connect(google, fake)
    data = pdf(words=INVOICE)
    shown = await files.from_email(USER, "बिल 1.pdf", data)
    orch = orchestrator(google, files, [send_call("nope.pdf"), send_call("बिल 1.pdf"), AgentTurn(text="Sent.")])
    action = (await orch.chat("send the bill to nisha", None, user_id=USER))["pending_action"]
    assert [f["id"] for f in action["arguments"]["files"]] == [shown.id] and not fake.uploads
    assert "Files: बिल 1.pdf" in describe_action("send_email", action["arguments"])
    await files.from_email(USER, "बिल 1.pdf", pdf(3))  # a newer one arrives before the yes
    assert (await orch.approve_action(action["action_id"], USER, edits={"body": "Here it is."}))["message"] == "Sent."
    [(about, raw)] = fake.uploads
    mail = message_from_bytes(raw, policy=policy.default)
    [part] = mail.iter_attachments()
    assert (part.get_filename(), part.get_content_type(), part.get_content()) == ("बिल 1.pdf", PDF, data)
    assert mail["To"] == "nisha@example.com" and "Here it is." in mail.get_body().get_content()
    assert about == {} and fake.sent == []


@pytest.mark.asyncio
async def test_a_reopened_chat_shows_the_same_files(google, fake, files) -> None:  # noqa: F811
    await connect(google, fake)
    await files.from_email(USER, "a.pdf", pdf())
    orch = orchestrator(google, files, [send_call("a.pdf"), AgentTurn(text="Sent.")], conversations=InMemoryConversationsStore())
    first = await orch.chat("send a.pdf to nisha", None, user_id=USER)
    rows = await orch.list_messages_for_user(USER, first["conversation_id"])
    [call] = rows[-1]["metadata"]["tool_calls"]
    assert json.loads(call["function"]["arguments"]) == first["pending_action"]["arguments"]
    await orch.approve_action(first["pending_action"]["action_id"], USER)
    assert len(fake.uploads) == 1 and (await orch.list_messages_for_user(USER, first["conversation_id"]))[-1]["content"] == "Sent."


@pytest.mark.asyncio
async def test_a_deleted_file_stops_the_email(google, fake, files) -> None:  # noqa: F811
    await connect(google, fake)
    row = await files.from_email(USER, "a.pdf", pdf())
    args = await pick(context(google, files), "a.pdf")
    await files.delete(USER, row.id)
    out = await use(context(google, files), "send_email", **args)
    assert out.startswith("Error: the email wasn’t sent") and not fake.uploads and not fake.sent
    assert "weren’t checked" in await use(context(google, files), "send_email", **SEND, files=["a.pdf"])


@pytest.mark.asyncio
async def test_a_reply_with_a_file_stays_in_its_thread(google, fake) -> None:  # noqa: F811
    await connect(google, fake)
    await gmail.send(google, USER, **SEND, reply_to_message_id="m1", files=[("a.csv", "text/csv", b"a,b\n1,2")])
    assert fake.uploads[0][0] == {"threadId": "t1"}
    fake.timeout_on_send = True
    with pytest.raises(GoogleError, match="may or may not"):
        await gmail.send(google, USER, **SEND, files=[("a.csv", "text/csv", b"a")])


@pytest.mark.asyncio
async def test_files_ask_even_when_the_bot_may_send(google, fake, files) -> None:  # noqa: F811
    """In a chat and in a task. Without files it sends by itself, as before."""
    await connect(google, fake)
    await files.from_email(USER, "a.pdf", pdf())
    rules = {"send_email": "allow"}
    from jarvis_ai.orchestrator.agent_loop import run_agent

    class Fits(ScriptedLLM):
        async def complete(self, message, system=None):
            return FITS

    plain = AgentTurn(tool_calls=[ToolCall(id="c0", name="send_email", arguments=SEND)])
    tools = build_default_registry(google=True, files=True)
    result = await run_agent(Fits([plain, send_call("a.pdf")]), tools, "send it", user_id=USER, tool_ctx=context(google, files, rules=rules))
    assert len(fake.sent) == 1 and not fake.uploads
    assert result.pending_action.arguments["files"][0]["name"] == "a.pdf"


@pytest.mark.asyncio
async def test_a_task_opens_and_sends_a_file(google, fake, files) -> None:  # noqa: F811
    await connect(google, fake)
    plan = {"title": "Send the invoice on", "steps": [
        {"name": "Open it", "tool": "open_email_file", "arguments": {"message_id": "m1", "name": "Invoice.pdf", "question": "total"}},
        {"name": "Send it", "tool": "send_email", "arguments": {**SEND, "files": ["Invoice.pdf"]}},
    ]}

    class Planner(ScriptedLLM):
        async def complete(self, message, system=None):
            return json.dumps(plan)

    llm, store, pending = Planner([]), InMemoryTasksStore(), InMemoryPendingActionsStore()
    runner = TaskRunner(store, planner_llm=llm, registry=build_default_registry(google=True, files=True, tasks=True),
                        pending_actions=pending, google=google, files=files)
    dispatch = InlineDispatcher(runner)
    service = TaskService(store, runner, pending, dispatch)
    task = await service.create(USER, "send the invoice Nisha mailed me to nisha@example.com")
    await dispatch.drain()
    task = await service.get(USER, task.id)
    assert task.status == "waiting", [(s.name, s.status, s.output) for s in task.steps]
    [row] = (await files.overview(USER))["files"]
    ask = next(s.ask for s in task.steps if s.ask)
    assert row.task_id == task.id and ask["arguments"]["files"][0]["id"] == row.id
    assert await files.for_tasks(USER, [task.id]) == {}  # it was opened, not made
    await service.approve_action(ask["action_id"], USER)
    await dispatch.drain()
    assert (await service.get(USER, task.id)).status == "done" and len(fake.uploads) == 1


@pytest.mark.asyncio
async def test_later_steps_see_the_file_itself(google, fake, files) -> None:  # noqa: F811
    """Also one that an earlier task opened and kept."""
    await connect(google, fake)
    await files.from_email(USER, *fake.attached[0], task_id="before")
    plan = {"title": "Sum it up", "steps": [
        {"name": "Open it", "tool": "open_email_file", "arguments": {"message_id": "m1", "name": "Invoice.pdf", "question": "total"}},
        {"name": "Think"}, {"name": "Write it"},
    ]}
    told = []

    class Model(ScriptedLLM):
        async def complete(self, message, system=None):
            return json.dumps(plan)

        async def agent_turn(self, messages, tools):
            told.append(messages[0]["content"])
            return AgentTurn(text="A short retelling")

    store, pending = InMemoryTasksStore(), InMemoryPendingActionsStore()
    runner = TaskRunner(store, planner_llm=Model([]), registry=build_default_registry(google=True, files=True, tasks=True),
                        pending_actions=pending, google=google, files=files)
    dispatch = InlineDispatcher(runner)
    task = await TaskService(store, runner, pending, dispatch).create(USER, "sum up the invoice Nisha mailed me")
    await dispatch.drain()
    assert (await store.get(USER, task.id)).status == "done" and len(told) == 2
    assert all(INVOICE in t.split("opened earlier in this task")[1] for t in told)
    assert len((await files.overview(USER))["files"]) == 1


# ---------- the database ----------


@pytest.mark.asyncio
async def test_a_restart_with_email_files_works(tmp_path) -> None:
    """All migrations run on every start, so none may refuse what a later version saved."""
    if not (url := os.environ.get("JARVIS_TEST_DATABASE_URL")):
        pytest.skip("needs JARVIS_TEST_DATABASE_URL")
    from jarvis_ai.billing import build_billing
    from jarvis_ai.config.settings import Settings
    from jarvis_ai.db import create_pool, run_migrations
    from jarvis_ai.files.storage import LocalStorage

    pool = await create_pool(url)
    await run_migrations(pool)
    kept, user = Files(FilesRepository(pool), LocalStorage(str(tmp_path), "http://here"), build_billing(Settings(plan_limits_enabled=True))), str(uuid4())
    row = await kept.from_email(user, "a.pdf", pdf(), bot_id="b1", conversation_id="c1", task_id="t1")
    assert (row.source, row.bot_id, row.conversation_id, row.task_id, row.version) == ("email", "b1", "c1", "t1", 1)
    assert await kept.for_tasks(user, ["t1"]) == {}
    again = await kept.from_email(user, "a.pdf", pdf(), bot_id="b1", task_id="t2")
    assert (again.id, again.task_id, again.conversation_id) == (row.id, "t2", None)
    await run_migrations(pool)
    assert (await kept.get(user, row.id)).source == "email"
    await pool.close()
