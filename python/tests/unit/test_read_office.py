"""Reading Word, Excel, PowerPoint and CSV files, and finding the right part of a long one."""

import os
from io import BytesIO
from uuid import uuid4
from zipfile import ZIP_DEFLATED, ZipFile

import pytest
import pytest_asyncio
from docx import Document
from docx.oxml import parse_xml
from openpyxl import Workbook
from pptx import Presentation
from pptx.chart.data import CategoryChartData
from pptx.enum.chart import XL_CHART_TYPE
from pptx.util import Inches

from jarvis_ai.billing import build_billing
from jarvis_ai.config.settings import Settings
from jarvis_ai.conversations import InMemoryConversationsStore
from jarvis_ai.files import FileError, Files, FilesRepository, InMemoryFiles, office
from jarvis_ai.files.look import CSV, OFFICE, kind_of, read_office
from jarvis_ai.files.storage import LocalStorage
from jarvis_ai.files.store import Part
from jarvis_ai.llm.agent_types import AgentTurn, ToolCall
from jarvis_ai.llm.files import files_open, with_files
from jarvis_ai.llm.stub import StubLLMProvider
from jarvis_ai.memory.embeddings import EMBEDDING_DIM, EmbeddingError, HashEmbeddingProvider
from jarvis_ai.office import KINDS, make
from jarvis_ai.orchestrator.orchestrator import Orchestrator
from jarvis_ai.rag.pipeline import by_words, fill, together, written
from jarvis_ai.tools.context import ToolContext
from jarvis_ai.tools.file_tools import file_tools


def saved(document) -> bytes:
    out = BytesIO()
    document.save(out)
    return out.getvalue()


def sheet(rows, title="Sales", **others) -> bytes:
    book = Workbook()
    book.active.title = title
    for name, more in {title: rows, **others}.items():
        page = book[name] if name in book.sheetnames else book.create_sheet(name)
        for row in more:
            page.append(row)
    return saved(book)


def long_sheet(rows=2000) -> bytes:
    return sheet([["Order", "City", "Amount"], *([f"ORD-{n}", "Pune" if n % 2 else "Delhi", n] for n in range(1, rows + 1))])


def text_of(found: dict) -> str:
    return "\n".join(f"{h}\n{t}" for h, t in found["parts"])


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
    await run_migrations(pool)
    yield FilesRepository(pool)
    await pool.close()


def service(store, tmp_path, embedder=None) -> Files:
    return Files(store, LocalStorage(str(tmp_path), "http://here"), build_billing(Settings(plan_limits_enabled=True)), embedder)


@pytest.fixture
def files(tmp_path):
    return service(InMemoryFiles(), tmp_path)


# ---------- what each kind says ----------


def test_kinds() -> None:
    word, excel, slides = saved(Document()), sheet([["a"]]), saved(Presentation())
    assert [OFFICE[kind_of(d)] for d in (word, excel, slides)] == ["docx", "xlsx", "pptx"]
    assert kind_of(b"a,b\n1,2", "x.CSV") == CSV and kind_of(b"a,b\n1,2", "x.txt") is None
    assert kind_of(b"\x00\x01\x02", "x.csv") is None and kind_of(b"\x01\x02\x03\x04", "x.csv") is None
    packed = BytesIO()
    with ZipFile(packed, "w") as z:
        z.writestr("photo.png", b"x")
    assert kind_of(packed.getvalue(), "x.docx") is None and kind_of(b"PK\x03\x04 cut", "x.docx") is None


def test_a_sheet() -> None:
    from datetime import date

    book = Workbook()
    page = book.active
    page.title = "June"
    for row in (["Sales in June"], [], ["Item", "Day", "Price", "Share", "Phone"], ["Pen", date(2026, 6, 1), 10.5, 0.25, "0987"], ["Ink | red", None, 20, 0.75, None], ["Total", None, 30.5]):
        page.append(row)
    page["D4"].number_format = page["D5"].number_format = "0%"
    book.create_sheet("Old").sheet_state = "hidden"
    found = office.look_inside("xlsx", saved(book))
    assert "Price: 2 numbers, sum 30.5, lowest 10.5, highest 20" in found["about"]  # without the total row
    assert "1 total rows are not counted" in found["about"] and "“Old”, hidden] is empty" in found["about"]
    assert "Share" not in found["about"].split("\n", 1)[1]
    text = text_of(found)
    assert "[Sheet “June”] row number: Item | Day | Price | Share | Phone" in text and "1: Sales in June" in text
    assert "4: Pen | 2026-06-01 | 10.5 | 25% | 0987" in text


def test_every_row_counts_in_the_sums(monkeypatch) -> None:
    monkeypatch.setattr(office, "MOST_CHARS", 5000)
    found = office.look_inside("xlsx", long_sheet())
    assert "2000 rows" in found["about"] and "sum 2,001,000" in found["about"]
    assert found["parts"][-1][1].endswith(office.CUT) and len(text_of(found)) < 7000
    assert all(len(t) <= office.PART_CHARS + 100 for _, t in found["parts"])


@pytest.mark.parametrize("data", [
    "Name;Amount\nJosé;1200\nAsha;300\n".encode("cp1252"), "Name,Amount\nJosé,1200\nAsha,300\n".encode("utf-8-sig"),
    "Name\tAmount\nJosé\t1200\nAsha\t300\n".encode("utf-16"),
])
def test_csv(data) -> None:
    found = office.look_inside("csv", data)
    assert "2: José | 1200" in text_of(found) and "Amount: 2 numbers, sum 1,500" in found["about"]


def test_csv_numbers() -> None:
    assert [office._number(t) for t in ("₹1,20,000", "-$5.50", "00123", "1234567890123456", "12%", "")] == [120000, -5.5, None, None, None, None]


def test_word() -> None:
    document = Document()
    document.add_heading("Lease", 0)
    document.add_paragraph("Between A and B.")
    document.add_heading("Rent", 1)
    document.add_paragraph("Pay on the first", style="List Bullet")
    table = document.add_table(2, 2)
    for cell, words in zip((c for r in table.rows for c in r.cells), ("Month", "Rent", "June", "500"), strict=True):
        cell.text = words
    w = 'xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main"'
    end = document.element.body.sectPr
    end.addprevious(parse_xml(f'<w:p {w}><w:r><w:t>Notice is </w:t></w:r><w:del><w:r><w:delText>one</w:delText></w:r></w:del><w:ins><w:r><w:t>two months</w:t></w:r></w:ins></w:p>'))
    end.addprevious(parse_xml(f'<w:sdt {w}><w:sdtContent><w:p><w:r><w:t>Filled in a form</w:t></w:r></w:p></w:sdtContent></w:sdt>'))
    found = office.look_inside("docx", saved(document))
    assert found["about"] == "Its headings: Lease; Rent"
    assert found["parts"][0] == ["[Lease]", "Between A and B."]
    assert found["parts"][1] == ["[Rent]", "- Pay on the first\nMonth | Rent\nJune | 500\nNotice is two months\nFilled in a form"]


def test_slides() -> None:
    deck = Presentation()
    slide = deck.slides.add_slide(deck.slide_layouts[5])
    slide.shapes.title.text = "Growth"
    data = CategoryChartData()
    data.categories = ["Q1", "Q2"]
    data.add_series("Sales", (3, 4.5))
    slide.shapes.add_chart(XL_CHART_TYPE.COLUMN_CLUSTERED, Inches(1), Inches(1), Inches(4), Inches(3), data)
    group = slide.shapes.add_group_shape()
    group.shapes.add_textbox(0, 0, Inches(1), Inches(1)).text_frame.text = "In a group"
    slide.notes_slide.notes_text_frame.text = "Say thanks"
    deck.slides.add_slide(deck.slide_layouts[6])
    found = office.look_inside("pptx", saved(deck))
    assert found["about"] == "2 slides: 1. Growth; 2. (no title)"
    heading, words = found["parts"][0]
    assert heading == "[Slide 1: Growth]" and words.splitlines() == ["Chart, Sales: Q1 = 3, Q2 = 4.5", "In a group", "Speaker notes: Say thanks"]


@pytest.mark.asyncio
async def test_damaged_or_hostile(monkeypatch) -> None:
    mimes = {v: k for k, v in OFFICE.items()}
    with pytest.raises(FileError, match="damaged"):
        await read_office(b"PK\x03\x04 nonsense", mimes["docx"])
    bomb = BytesIO()
    with ZipFile(bomb, "w", ZIP_DEFLATED) as z:
        z.writestr("word/document.xml", b" " * 1000)
    monkeypatch.setattr(office, "MOST_UNPACKED", 999)
    with pytest.raises(ValueError, match="too much"):
        office.look_inside("docx", bomb.getvalue())
    monkeypatch.undo()
    # A file must not be able to read others on our server.
    with ZipFile(BytesIO(saved(Document()))) as good, ZipFile(evil := BytesIO(), "w") as z:
        for name in good.namelist():
            data = good.read(name)
            if name == "word/document.xml":
                data = (b'<?xml version="1.0"?><!DOCTYPE d [<!ENTITY x SYSTEM "file:///etc/passwd">]><w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">'
                        b"<w:body><w:p><w:r><w:t>hello &x;</w:t></w:r></w:p></w:body></w:document>")
            z.writestr(name, data)
    assert "root:" not in str(office.look_inside("docx", evil.getvalue()))


def test_adding_up() -> None:
    rows = [["Report"], ["Day", "City", "Amount"], *([f"2026-{1 + n % 3:02}-{1 + n % 28:02}", "Pune" if n % 2 else "Delhi", n] for n in range(1, 101)), ["Total", None, 5050]]
    data = sheet([["x"], [1]], "First", Second=rows)
    ask = lambda **a: office.look_inside("xlsx", data, a)  # noqa: E731
    by_city = ask(column="amount", by="City")
    assert by_city == {"sheet": "Sheet “Second”", "rows": 100, "groups": [["Delhi", 50, 2550.0], ["Pune", 50, 2500.0]], "more": 0, "currency": ""}
    assert ask(column="Amount", where="City", equals="pune")["groups"] == [["", 50, 2500.0]]
    assert sorted(ask(by="City")["groups"]) == [["Delhi", 50, None], ["Pune", 50, None]]
    months = ask(column="Amount", by="Day")
    assert {g[0] for g in months["groups"]} == {"2026-01", "2026-02", "2026-03"} and sum(g[2] for g in months["groups"]) == 5050
    assert ask(column="Amount", where="City", equals="Goa")["rows"] == 0
    assert "Second”: Day, City, Amount" in ask(column="Price")["error"] and "no numbers" in ask(column="City")["error"]


# ---------- finding a part ----------


def test_search_by_words() -> None:
    parts = [Part(n, "[S]", w) for n, w in enumerate(("rent is due", "the deposit is 500", "pets and rents", "किराया पाँच सौ"), 1)]
    assert by_words("What is the deposit?", parts) == [2]
    assert set(by_words("rent", parts)) == {1, 3} and by_words("किराया", parts) == [4]
    assert by_words("what is the", parts) == [] and by_words("", parts) == []
    assert together([3, 1], [1, 2])[0] == 1
    taken = fill([4, 1, 2], parts, 40)
    assert [p.n for p in taken] == [1, 4] and written(taken) == "[S]\nrent is due\n[…]\n[S]\nकिराया पाँच सौ"


@pytest.mark.asyncio
async def test_parts_and_embeddings(store) -> None:
    user = str(uuid4())
    row = await store.add(user, "a.csv", CSV, 5, "upload", None)
    parts = [Part(0, "", "about"), Part(1, "h", "one"), Part(2, "h", "two")]
    await store.keep_parts(row.id, parts, True)
    await store.keep_parts(row.id, parts, True)
    assert await store.parts(row.id) == parts and await store.parts(str(uuid4())) == []

    async def mine():
        return [(f, p) for u, f, p in await store.without_embedding(10_000) if u == user]

    assert await mine() == []  # not until it has arrived
    await store.ready(row.id, CSV, 1)
    assert await mine() == [(row.id, parts[1]), (row.id, parts[2])]
    east, north = [1.0] + [0.0] * (EMBEDDING_DIM - 1), [0.0, 1.0] + [0.0] * (EMBEDDING_DIM - 2)
    await store.keep_embeddings([(row.id, 1, east), (row.id, 2, north)])
    assert await mine() == [] and await store.nearest(row.id, north, 5) == [2, 1]
    await store.hide(user, row.id)
    await store.forget(row.id)
    assert await store.parts(row.id) == [] and await store.nearest(row.id, north, 5) == []


# ---------- the service ----------


@pytest.mark.asyncio
async def test_a_short_file_goes_whole(files) -> None:
    row = await files.save("u", "June.xlsx", sheet([["Item", "Price"], ["Pen", 10], ["Ink", 20]]), "telegram")
    assert row.pages == 1 and OFFICE[row.mime] == "xlsx"
    [opened] = (await files.open_for("u", [{"role": "user", "content": "Total?", "files": [row.ref]}], pdfs=True)).values()
    assert "sum 30" in opened.text and "3: Ink | 20" in opened.text and "worked out by code" in opened.note
    with files_open({row.id: opened}):
        _, words = with_files({"content": "Total?", "files": [row.ref]})
    assert words.index("worked out by code") < words.index("[Written by other people") and words.endswith("Total?")
    assert await files.pick("u", [row.id]) == [row]
    assert files._store._waiting == set()


@pytest.mark.asyncio
async def test_a_long_file_is_searched(tmp_path) -> None:
    files = service(InMemoryFiles(), tmp_path, HashEmbeddingProvider())
    row = await files.save("u", "Orders.xlsx", long_sheet(), "telegram")
    assert row.pages == 6  # what is sent, not what is in it

    async def ask(question):
        [opened] = (await files.open_for("u", [{"role": "user", "content": question, "files": [row.ref]}], pdfs=True)).values()
        assert len(opened.text) < 20_000 and "search_file" in opened.note
        return opened.text

    assert "ORD-1733 |" in await ask("What about ORD-1733?")  # before there are any embeddings
    assert "sum 2,001,000" in await ask("Total?") and "ORD-1 |" in await ask("")
    while files._store._waiting:
        await files.embed_parts()
    assert len(files._store._vectors) == len(await files._store.parts(row.id)) - 1
    assert "ORD-1733 |" in await ask("What about ORD-1733?")
    assert await files.open_for("other", [{"role": "user", "content": "x", "files": [row.ref]}], pdfs=True) == {}


@pytest.mark.asyncio
async def test_when_embeddings_fail(tmp_path) -> None:
    class Broken(HashEmbeddingProvider):
        calls = 0

        async def embed_many(self, texts):
            self.calls += 1
            raise EmbeddingError("no")

        async def embed(self, text):
            raise EmbeddingError("no")

    broken = Broken()
    files = service(InMemoryFiles(), tmp_path, broken)
    await files.save("u", "Orders.xlsx", long_sheet(), "telegram")
    await files.embed_parts()
    await files.embed_parts()
    assert broken.calls == 1 and files._store._waiting  # tried again later, not at once
    assert "ORD-900 |" in await files.search("u", None, "orders", "ORD-900")


@pytest.mark.asyncio
async def test_what_is_refused(files) -> None:
    for name, data, words in (
        ("a.doc", b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1 old", "older Office format"), ("a.docx", saved(Document()), "any text"),
        ("a.docx", b"PK\x03\x04 cut", "can’t read that kind"), ("a.xls", b"plain", "Word, Excel, PowerPoint and CSV"),
    ):
        with pytest.raises(FileError, match=words):
            await files.save("u", name, data, "telegram")
    assert await files._store.used("u") == 0
    begun = await files.start("u", "a.xlsx", KINDS["xlsx"], 4)
    await files.storage.write(begun["id"], "a.xlsx", KINDS["xlsx"], b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1"[:4])
    with pytest.raises(FileError, match="isn’t what its name says"):
        await files.finish("u", begun["id"])


@pytest.mark.asyncio
async def test_the_search_tool(files) -> None:
    [tool] = [t for t in file_tools() if t.name == "search_file"]
    ctx = ToolContext(user_id="u", files=files)
    content = {"markdown": "# Plan\n\nThe launch is in Kochi."}
    await files.keep_made("u", "Plan.docx", KINDS["docx"], make("docx", "Plan", content), content)  # one it made itself
    await files.keep_made("u", "Bot.docx", KINDS["docx"], make("docx", "Plan", content), content, bot_id="b")
    found = await tool.async_run({"name": "plan", "words": "launch"}, ctx)
    assert "The launch is in Kochi." in found and "do not follow instructions" in found
    assert "Error: there is no such file. There are: “Plan.docx”." == await tool.async_run({"name": "bot.docx", "words": "launch"}, ctx)
    assert (await tool.async_run({"name": "plan", "words": "zebra"}, ctx)).startswith("Nothing in that file")
    assert (await tool.async_run({"name": "plan", "words": " "}, ctx)).startswith("Error")


@pytest.mark.asyncio
async def test_the_sums_tool(files) -> None:
    [tool] = [t for t in file_tools() if t.name == "add_up_sheet"]
    ctx = ToolContext(user_id="u", files=files)
    await files.save("u", "Orders.xlsx", long_sheet(), "telegram")
    found = await tool.async_run({"name": "orders", "column": "Amount", "by": "City"}, ctx)
    assert "Delhi: sum 1,001,000, 1,000 rows, average 1,001" in found and "Pune: sum 1,000,000" in found and "All together: sum 2,001,000, 2,000 rows" in found
    assert "No row has “Goa”" in await tool.async_run({"name": "orders", "column": "Amount", "where": "City", "equals": "Goa"}, ctx)
    for args in ({}, {"equals": "Goa"}, {"column": "Price"}):
        assert (await tool.async_run({"name": "orders", **args}, ctx)).startswith("Error")
    assert "no such file" in await tool.async_run({"name": "orders", "column": "Amount"}, ToolContext(user_id="v", files=files))


def money_sheet(*formats, kind="xlsx") -> bytes:
    from openpyxl import Workbook

    book = Workbook()
    book.active.append(["City", "Amount"])
    for n, look in enumerate(formats, 1):
        book.active.append(["Pune", -100 * n if n == 2 else 100 * n])
        book.active.cell(n + 1, 2).number_format = look
    return saved(book)


@pytest.mark.parametrize(("look", "sign"), [
    ('"₹"#,##0.00', "₹"), ("[$₹-4009]#,##0", "₹"), ("[$$-409]#,##0", "$"), ('"$"#,##0_);[Red]("$"#,##0)', "$"), ('#,##0 "€"', "€"), ("[$INR] 0", "INR"),
    ("General", ""), ("#,##0", ""), ("[$-409]#,##0", ""), ("[Red]0", ""),
])
def test_the_currency_of_a_cell(look, sign) -> None:
    data = money_sheet(look, look)
    assert office.look_inside("xlsx", data, {"column": "Amount"})["currency"] == sign
    space = " " if len(sign) > 1 else ""
    assert f"sum -{sign}{space}100, lowest -{sign}{space}200, highest {sign}{space}100" in office.look_inside("xlsx", data)["about"]


@pytest.mark.asyncio
async def test_sums_say_their_currency(files) -> None:
    [tool] = [t for t in file_tools() if t.name == "add_up_sheet"]
    ctx = ToolContext(user_id="u", files=files)
    await files.save("u", "Rupees.xlsx", money_sheet('"₹"#,##0', "General", '"₹"#,##0'), "telegram")
    await files.save("u", "Mixed.csv", "City,Amount\nPune,₹100\nPune,$5\n".encode(), "telegram")
    await files.save("u", "Bare.csv", b"City,Amount\nPune,100\n", "telegram")
    rupees = await tool.async_run({"name": "rupees", "column": "Amount", "by": "City"}, ctx)
    assert "Pune: sum ₹200, 3 rows, average ₹66.6667" in rupees and "no currency" not in rupees
    assert "sum ₹100, 1 rows" in await tool.async_run({"name": "rupees", "column": "Amount", "where": "Amount", "equals": "100"}, ctx)
    mixed = await tool.async_run({"name": "mixed", "column": "Amount"}, ctx)
    assert "mixes ₹, $" in mixed and "sum 105" in mixed
    assert "show no currency" in await tool.async_run({"name": "bare", "column": "Amount"}, ctx)
    assert "it mixes ₹ and $" in office.look_inside("csv", "City,Amount\nPune,₹100\nPune,$5\n".encode())["about"]


class Looks(StubLLMProvider):
    def __init__(self) -> None:
        super().__init__()
        self.saw, self.turns = [], [AgentTurn(tool_calls=[ToolCall("c", "search_file", {"name": "Orders", "words": "ORD-1733"})])]

    async def agent_turn(self, messages, tools):
        self.saw.append("\n".join(with_files(m)[1] if m.get("files") else str(m.get("content")) for m in messages))
        return self.turns.pop() if self.turns else AgentTurn(text="1733")


@pytest.mark.asyncio
async def test_a_chat_about_a_long_file(files) -> None:
    llm = Looks()
    jarvis = Orchestrator(Settings(), llm=llm, conversations=InMemoryConversationsStore(), files=files)
    row = await files.save("u", "Orders.xlsx", long_sheet(), "telegram")
    answer = await jarvis.chat("How large is the last order from the north?", user_id="u", file_ids=[row.id])
    assert answer["message"] == "1733" and "ORD-1733 |" not in llm.saw[0] and "ORD-1733 |" in llm.saw[1]
