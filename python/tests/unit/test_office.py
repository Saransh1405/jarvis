"""Files Jarvis makes: what is in them, their versions, and where they show up."""

import asyncio
import json
import os
from datetime import datetime
from io import BytesIO
from types import SimpleNamespace
from uuid import uuid4
from zipfile import ZipFile

import pytest
import pytest_asyncio
from docx import Document
from pptx import Presentation
from pypdf import PdfReader

from jarvis_ai.billing import build_billing
from jarvis_ai.billing.plans import PlanLimitError
from jarvis_ai.channels.base import OutboundMessage, UserChannel
from jarvis_ai.channels.telegram_api import HttpxTelegramClient, TelegramAdapter
from jarvis_ai.config.settings import Settings
from jarvis_ai.conversations import InMemoryConversationsStore
from jarvis_ai.files import Files, FilesRepository, InMemoryFiles
from jarvis_ai.files.storage import LocalStorage, StorageError
from jarvis_ai.files.store import Made
from jarvis_ai.llm.agent_types import CUT_OFF, AgentTurn, ToolCall
from jarvis_ai.llm.openai_provider import read_calls
from jarvis_ai.llm.stub import StubLLMProvider
from jarvis_ai.observability.tool_log import redact
from jarvis_ai.office import KINDS, MakeError, make
from jarvis_ai.orchestrator.orchestrator import Orchestrator
from jarvis_ai.tools.context import ToolContext
from jarvis_ai.tools.registry import build_default_registry

TEXT = """# Offer

Total **₹1,24,500**. See [our site](https://example.com/a?b=1&c=2).

1. Plan
   - Measure
2. Build

Then:

1. Open

| Item | Price |
|:--|--:|
| Flour | ₹120.00 |

नमस्ते, यह परीक्षण है।
"""


def sheet(columns, rows, name="S") -> dict:
    return {"sheets": [{"name": name, "columns": columns, "rows": rows}]}


def cells(data: bytes, n=1) -> dict[str, tuple]:
    """{cell: (value, formula, style)}, read from the file itself."""
    from lxml import etree

    ns = {"m": "http://schemas.openxmlformats.org/spreadsheetml/2006/main"}
    with ZipFile(BytesIO(data)) as z:
        words = ["".join(si.itertext()) for si in etree.fromstring(z.read("xl/sharedStrings.xml")).findall("m:si", ns)]
        page = etree.fromstring(z.read(f"xl/worksheets/sheet{n}.xml"))
    found = {}
    for c in page.iterfind(".//m:c", ns):
        value = c.findtext("m:v", namespaces=ns)
        if value is not None:
            value = words[int(value)] if c.get("t") == "s" else float(value) if value else ""
        found[c.get("r")] = (value, c.findtext("m:f", namespaces=ns))
    return found


# ---------- each kind ----------


def test_word() -> None:
    document = Document(BytesIO(make("docx", "Offer", {"markdown": TEXT})))
    said = [p.text for p in document.paragraphs]
    assert "Offer" in said and "नमस्ते, यह परीक्षण है।" in said
    assert [[c.text for c in r.cells] for r in document.tables[0].rows] == [["Item", "Price"], ["Flour", "₹120.00"]]
    assert "https://example.com/a?b=1&c=2" in [r.target_ref for r in document.part.rels.values()]
    lists = {p.text: p._p.pPr.numPr.numId.val for p in document.paragraphs if p._p.pPr is not None and p._p.pPr.numPr is not None}
    assert lists["Plan"] == lists["Build"] != lists["Open"]  # the second list counts from 1 again


def test_pdf() -> None:
    reader = PdfReader(BytesIO(make("pdf", "Offer", {"markdown": TEXT})))
    said = reader.pages[0].extract_text()
    assert "₹1,24,500" in said and "Flour" in said and len(reader.pages) == 1
    links = [a.get_object()["/A"]["/URI"] for a in reader.pages[0]["/Annots"]]
    assert links == ["https://example.com/a?b=1&c=2"]
    with pytest.raises(MakeError):
        make("pdf", "x", {"markdown": "日本語"})  # letters the font lacks must not turn into boxes


def test_sheet_holds_real_numbers() -> None:
    columns = [{"heading": "Item"}, {"heading": "On", "type": "date"}, {"heading": "Qty", "type": "number", "total": True},
               {"heading": "Price", "type": "money"}, {"heading": "Sum", "type": "money", "total": True}, {"heading": "Tax", "type": "percent"}]
    got = cells(make("xlsx", "t", sheet(columns, [["Flour", "2026-12-01", "3", "₹1,20,000", "=C2*D2", "18%"], ["Sugar", "soon", "(2)", "-", "", "5 %"]])))
    assert got["B2"][0] == (datetime(2026, 12, 1) - datetime(1899, 12, 30)).days and got["B3"][0] == "soon"
    assert (got["C2"][0], got["C3"][0], got["D2"][0], got["D3"][0]) == (3, -2, 120000, "-")
    assert got["E2"] == (360000, "C2*D2") and (got["F2"][0], got["F3"][0]) == (0.18, 0.05)
    assert got["A4"][0] == "Total" and got["C4"] == (1, "SUM(C2:C3)") and got["E4"] == (360000, "SUM(E2:E3)")


def test_a_column_formula_fills_every_row() -> None:
    def column(heading, kind="number", **more):
        return {"heading": heading, "type": kind, **more}

    columns = [column("Qty"), column("Rate", "money"), column("GST", "percent"), column("Amount", "money", formula="=[qty]*[Rate]"),
               column("Total", "money", formula="ROUND([Amount]*(1+[GST]),2)", total=True), column("Share", "percent", formula="=[Total]/SUM([Total])")]
    shown = []
    got = cells(make("xlsx", "t", sheet(columns, [["12", "640", "5%", "9", "wrong", ""], ["30", "185.50", "5%"], ["2", "4250", "18%"]]), shown))
    assert [got[f"E{r}"][0] for r in (2, 3, 4, 5)] == [8064, 5843.25, 10030, 23937.25]
    assert (got["D4"][1], got["E3"][1], got["F4"][1]) == ("A4*B4", "ROUND(D3*(1+C3),2)", "E4/SUM(E$2:E$4)")
    assert "30 | 185.5 | 5% | 5,565.0 | 5,843.25 | 24.4107%" in shown[0] and "23,937.25" in shown[0]
    for formula, says in (("=A2*2", "headings"), ("=[Nope]*2", r"no column \[Nope\]"), ("=WEBSERVICE([a])", "WEBSERVICE"), ("=5", "headings")):
        with pytest.raises(MakeError, match=says):
            make("xlsx", "t", sheet([column("a", formula=formula)], [["1"]]))
    with pytest.raises(MakeError, match="with its sign"):
        make("xlsx", "t", sheet([column("a", "percent")], [["0.05"]]))


def test_sheet_text_is_never_a_formula() -> None:
    got = cells(make("xlsx", "t", sheet([{"heading": "=1+1"}], [['=HYPERLINK("http://bad.example")'], ["007"], ["http://a.example"]])))
    assert [got[c] for c in ("A1", "A2", "A3", "A4")] == [("=1+1", None), ('=HYPERLINK("http://bad.example")', None), ("007", None), ("http://a.example", None)]


@pytest.mark.parametrize("cell", ['=HYPERLINK("http://x","y")', '=WEBSERVICE("http://x")', "=[Book2]S!A1", "=cmd|' /C calc'!A0", "=1/0", "=A9/B9", "about 5"])
def test_sheet_refuses(cell) -> None:
    with pytest.raises(MakeError, match="cell A2"):
        make("xlsx", "t", sheet([{"heading": "n", "type": "number"}], [[cell]]))


def test_a_formula_we_cannot_work_out_shows_no_wrong_number() -> None:
    got = cells(make("xlsx", "t", sheet([{"heading": "a", "type": "number"}, {"heading": "b", "type": "number"}], [["2", "=IF(A2>1,5,6)"], ["=A2+B2", "=ROUND(A2,1)"]])))
    assert got["B2"] == ("", "IF(A2>1,5,6)") and got["A3"][0] == "" and got["A2"][0] == 2


def test_slides() -> None:
    slides = [{"title": "Plan", "subtitle": "For us"}, {"title": "Why", "points": ["Up **40%**", "Rent"], "notes": "Slowly"}, {"title": "Cost", "table": [["Item", "Cost"], ["Oven", "₹4,00,000"]]}]
    deck = Presentation(BytesIO(make("pptx", "x", {"slides": slides})))
    first, why, cost = deck.slides
    assert (first.shapes.title.text, why.shapes.title.text, why.placeholders[1].text) == ("Plan", "Why", "Up 40%\nRent")
    assert why.notes_slide.notes_text_frame.text == "Slowly"
    assert [s.table.cell(1, 1).text for s in cost.shapes if s.has_table] == ["₹4,00,000"]
    assert "notesMasterIdLst" in ZipFile(BytesIO(make("pptx", "x", {"slides": slides}))).read("ppt/presentation.xml").decode()
    assert (first.placeholders[1].text, len(deck.slides)) == ("For us", 3)
    for bad in ({"title": "", "points": ["a"]}, {"title": "a", "points": ["x"] * 9}, {"title": "a", "points": ["x" * 800]}, {"title": "a", "table": [["a", "b"], ["c"]]}):
        with pytest.raises(MakeError, match="Slide 1"):
            make("pptx", "x", {"slides": [bad]})


def test_no_slide_is_added() -> None:
    def deck(*slides):
        return [[p.placeholder_format.idx for p in s.placeholders] for s in Presentation(BytesIO(make("pptx", "x", {"slides": [*slides]}))).slides]

    opening, points = {"title": "Plan", "subtitle": "For us"}, {"title": "Why", "points": ["a"]}
    assert deck(opening, points, points, points) == [[0, 1]] * 4
    assert len(deck(opening, points, {"title": ""}, {})) == 2  # empty ones are dropped
    both = Presentation(BytesIO(make("pptx", "x", {"slides": [points | {"table": [["a", "b"], ["c", "d"]]}]}))).slides[0]
    table = next(s for s in both.shapes if s.has_table)
    assert both.placeholders[1].text == "a" and table.top >= both.placeholders[1].top + both.placeholders[1].height
    with pytest.raises(MakeError, match="too full"):
        deck({"title": "a", "points": ["x"] * 4, "table": [["a"]]})
    assert deck(points, points) == [[0, 1]] * 2 and deck({"title": "Plan"}) == [[0]]


@pytest.mark.parametrize(("kind", "content"), [
    ("docx", {}), ("pdf", {"markdown": " \n"}), ("exe", {"markdown": "x"}), ("xlsx", {}), ("xlsx", {"sheets": ["x"]}), ("pptx", {"slides": "x"}),
    ("xlsx", sheet([], [])), ("xlsx", sheet([{"heading": "a"}], [["1", "2"]])), ("docx", {"markdown": "x" * 200_000}),
])
def test_what_makes_no_file(kind, content) -> None:
    with pytest.raises(MakeError):
        make(kind, "x", content)


def test_letters_office_cannot_hold() -> None:
    odd = "a\x00b\x0bc\ud800"
    for kind, content in (("docx", {"markdown": odd}), ("pdf", {"markdown": odd}), ("xlsx", sheet([{"heading": odd}], [[odd]], odd)), ("pptx", {"slides": [{"title": odd, "notes": odd}]})):
        assert make(kind, odd, content)


@pytest.mark.parametrize("first", ["api.main", "jobs.__main__", "delivery", "tools.file_tools", "files", "images", "policy"])
def test_nothing_imports_in_a_circle(first) -> None:
    """Each may be what a process loads first. Within these tests the order hides a circle."""
    import subprocess
    import sys

    done = subprocess.run([sys.executable, "-c", f"import jarvis_ai.{first}"], capture_output=True, text=True, env=os.environ | {"DATABASE_URL": ""})
    assert done.returncode == 0, done.stderr


# ---------- keeping them ----------


@pytest_asyncio.fixture(params=["memory", "postgres"])
async def store(request):
    if request.param == "memory":
        yield InMemoryFiles()
        return
    if not (url := os.environ.get("JARVIS_TEST_DATABASE_URL")):
        pytest.skip("needs JARVIS_TEST_DATABASE_URL")
    from jarvis_ai.db import create_pool, run_migrations

    pool = await create_pool(url)
    await run_migrations(pool)
    yield FilesRepository(pool)
    await pool.close()


@pytest.mark.asyncio
async def test_versions(store) -> None:
    user, other, mime = str(uuid4()), str(uuid4()), KINDS["xlsx"]

    async def add(who=user, name="Budget.xlsx", source="made", **about):
        row = await store.add(who, name, mime, 5, source, None, Made({"n": "₹"}, **about) if source == "made" else None)
        return await store.ready(row.id, mime, 1)

    assert sorted(f.version for f in await asyncio.gather(*(add(task_id="t1") for _ in range(3)))) == [1, 2, 3]
    assert [(await add(**k)).version for k in ({"who": other}, {"bot_id": "b"}, {"name": "Other.xlsx"}, {"source": "upload"})] == [1, 1, 1, 1]
    fourth = await add(conversation_id="c", task_id="t2")
    assert (fourth.version, fourth.conversation_id, fourth.task_id) == (4, "c", "t2")
    assert await store.content(user, fourth.id) == {"n": "₹"} and await store.content(other, fourth.id) is None
    assert [f.version for f in await store.for_tasks(user, ["t1", "t2"])] == [1, 2, 3, 4]
    assert await store.for_tasks(other, ["t1"]) == []
    await store.hide(user, fourth.id)
    assert await store.content(user, fourth.id) is None and (await add()).version == 5  # a number is never used twice


@pytest.fixture
def files(tmp_path):
    return Files(InMemoryFiles(), LocalStorage(str(tmp_path), "http://here"), build_billing(Settings(plan_limits_enabled=True)))


def tool(name):
    return build_default_registry(files=True).get(name)


BUDGET = {"name": "Budget.xlsx", **sheet([{"heading": "A", "type": "number"}], [["1"]])}


@pytest.mark.asyncio
async def test_the_tools(files, monkeypatch) -> None:
    ctx = ToolContext(user_id="u", files=files, conversation_id="c")
    assert "Made “Budget.xlsx”." in await tool("create_spreadsheet").async_run(BUDGET, ctx)
    assert "version 2" in await tool("create_spreadsheet").async_run(BUDGET, ctx)
    assert "Made “a b.pdf”" in await tool("create_document").async_run({"name": "a/b", "format": "pdf", "markdown": "Hi"}, ctx)
    assert [f["name"] for f in ctx.made] == ["Budget.xlsx", "a b.pdf"]  # the second try took the first one's place
    row, data = await files.read("u", ctx.made[0]["id"])
    assert row.version == 2 and cells(data)["A2"][0] == 1
    read = await tool("open_made_file").async_run({"name": "budget"}, ctx)
    assert "version 2" in read and '"rows"' in read
    assert "Budget.xlsx" in await tool("open_made_file").async_run({"name": "nope"}, ctx)
    assert "open in the conversation" in await tool("open_made_file").async_run({"name": "budget"}, ToolContext(user_id="v", files=files))
    assert "short name" in await tool("create_document").async_run({"name": "/", "format": "pdf", "markdown": "Hi"}, ctx)
    assert (await tool("create_presentation").async_run({"name": "x", "slides": []}, ctx)).startswith("Error")
    assert await files.pick("u", [ctx.made[0]["id"]]) == [row]  # the AI can read back what it made
    with pytest.raises(PlanLimitError):
        await files.keep_made("u", "big.pdf", KINDS["pdf"], b"x" * 11_000_000, {})

    async def down(*_):
        raise StorageError("no")

    monkeypatch.setattr(files.storage, "write", down)
    before = len((await files._store.list("u")))
    assert (await tool("create_spreadsheet").async_run(BUDGET, ctx)).startswith("Error")
    assert len(await files._store.list("u")) == before and await files._store.used("u") == sum(f.size for f in await files._store.list("u"))


def test_only_where_files_are_kept() -> None:
    names = set(build_default_registry().names())
    assert not names & {"create_document", "open_made_file"}


def test_the_log_keeps_no_content() -> None:
    logged = json.dumps(redact("create_document", {"name": "x", "format": "pdf", "markdown": "my secret"}, "my secret"))
    assert "secret" not in logged


# ---------- in a chat ----------


class LLM(StubLLMProvider):
    def __init__(self, *turns) -> None:
        super().__init__()
        self.turns, self.seen = list(turns), []

    async def agent_turn(self, messages, tools):
        self.seen.append(messages[-1]["content"])
        return self.turns.pop(0) if self.turns else AgentTurn(text="Here it is.")


@pytest.mark.asyncio
async def test_a_chat_gives_the_file(files) -> None:
    def ask():
        return AgentTurn(tool_calls=[ToolCall("c", "create_spreadsheet", BUDGET)])

    chats = InMemoryConversationsStore()
    jarvis = Orchestrator(Settings(), llm=LLM(ask(), AgentTurn(text="Here it is."), ask()), conversations=chats, files=files)
    first = await jarvis.chat("Make a budget sheet", user_id="u")
    [ref] = first["files"]
    assert ref["name"] == "Budget.xlsx" and (await files.get("u", ref["id"])).conversation_id == first["conversation_id"]
    rows = await jarvis.list_messages_for_user("u", first["conversation_id"])
    assert rows[-1]["metadata"]["files"] == [ref]
    events = [e async for e in jarvis.stream_chat("Again", first["conversation_id"], user_id="u")]
    done = json.loads(events[-1].removeprefix("data: ")) if isinstance(events[-1], str) else events[-1]
    assert done["type"] == "done" and done["files"][0]["id"] != ref["id"]
    plain = await jarvis.chat("Thanks", first["conversation_id"], user_id="u")
    assert plain["files"] == []


@pytest.mark.asyncio
async def test_a_call_that_was_cut_off_does_nothing(files) -> None:
    llm = LLM(AgentTurn(tool_calls=[ToolCall("c", "create_document", {"name": "x", "format": "pdf", "markdown": "Half"}, cut_off=True)]))
    result = await Orchestrator(Settings(), llm=llm, conversations=InMemoryConversationsStore(), files=files).chat("Make it", user_id="u")
    assert result["files"] == [] and llm.seen[-1] == CUT_OFF and await files._store.list("u") == []


def test_a_provider_marks_it() -> None:
    def choice(arguments, why="tool_calls"):
        call = SimpleNamespace(id="1", function=SimpleNamespace(name="t", arguments=arguments))
        return SimpleNamespace(message=SimpleNamespace(tool_calls=[call]), finish_reason=why)

    assert [(c.arguments, c.cut_off) for x in (choice('{"a": 1}'), choice('{"a": "ha', "length"), choice('{"a": 1}', "length"), choice(""), choice("[1]")) for c in read_calls(x)] == [
        ({"a": 1}, False), ({}, True), ({"a": 1}, True), ({}, False), ({}, False)]


# ---------- in a task, and on Telegram ----------


@pytest.mark.asyncio
async def test_a_task_shows_its_files(files) -> None:
    from jarvis_ai.tasks import InlineDispatcher, InMemoryTasksStore, TaskRunner, TaskService
    from tests.unit.test_goal import LLM as GoalLLM
    from tests.unit.test_goal import finish

    llm = GoalLLM([AgentTurn(tool_calls=[ToolCall("c", "create_spreadsheet", BUDGET)]), finish("The budget is ready.")])
    tasks = InMemoryTasksStore()
    runner = TaskRunner(tasks, planner_llm=llm, registry=build_default_registry(tasks=True, files=True), pending_actions=None, files=files)
    dispatch = InlineDispatcher(runner)
    service = TaskService(tasks, runner, None, dispatch)
    task = await service.create("u", "Make a budget sheet")
    await dispatch.drain()
    task = await service.get("u", task.id)
    assert (task.status, task.sources) == ("done", ["Your files"]), task.error
    found = await files.for_tasks("u", [task.id])
    assert [f["name"] for f in found[task.id]] == ["Budget.xlsx"] and await files.for_tasks("v", [task.id]) == {}

    from jarvis_ai.tasks.routes import _shown

    request = SimpleNamespace(app=SimpleNamespace(state=SimpleNamespace(files=files)))
    assert (await _shown(request, "u", [task]))[0].files == found[task.id]


@pytest.mark.asyncio
async def test_telegram_gets_the_file_itself(files) -> None:
    import httpx

    sent = []

    def answer(request):
        sent.append((request.url.path.rsplit("/", 1)[1], request.read()))
        return httpx.Response(200, json={"ok": True, "result": {"message_id": 1}})

    client = HttpxTelegramClient("token", httpx.AsyncClient(transport=httpx.MockTransport(answer)))
    good = await files.keep_made("u", "Budget.xlsx", KINDS["xlsx"], b"DATA", {})
    chat = UserChannel("1", "u", "telegram", "77", None, "active")
    result = await TelegramAdapter(client, files).send(chat, OutboundMessage(text="Done", files=[good.ref, {"id": "gone", "name": "Old.pdf"}]))
    assert result.ok and [m for m, _ in sent] == ["sendMessage", "sendDocument", "sendMessage"]
    assert b"DATA" in sent[1][1] and b"Budget.xlsx" in sent[1][1] and b"77" in sent[1][1]
    assert "Old.pdf" in json.loads(sent[2][1])["text"]
