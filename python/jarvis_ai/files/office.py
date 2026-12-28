"""Reads one Word, Excel, PowerPoint or CSV file, in a process of its own, like pdf.py.

python office.py <docx|xlsx|pptx|csv>  <  file  ->  {"about": "...", "parts": [["heading", "text"], ...]}

about = what is in it, with sums of its columns, since a model gets sums wrong. A part is small enough to search for, and its
heading says where it is from: the slide, the section, or the sheet and its column names.
"""

import csv
import json
import re
import resource
import sys
import zipfile
from collections.abc import Iterable, Iterator
from datetime import date, datetime, time, timedelta
from io import BytesIO, StringIO

PART_CHARS = 1500
MOST_CHARS = 1_000_000
MOST_ABOUT = 5000
MOST_UNPACKED = 200_000_000  # a small file can unpack to one that fills the memory
MOST_COLUMNS = 60
CUT = "[The rest is left out: the file is too long.]"
_TOTAL = re.compile(r"\s*(grand |sub[- ]?)?totals?\b", re.IGNORECASE)

Section = tuple[str, Iterable[str]]  # its heading, its lines


def _one_line(text: str) -> str:
    return " ".join(text.split())


def _row(cells: list[str]) -> str:
    return " | ".join(_one_line(c) for c in cells)


# ---------- sheets ----------


def _cell(cell) -> tuple[str, float | None]:
    """(as people see it, its number)"""
    value = cell.value
    if value is None:
        return "", None
    if isinstance(value, bool):
        return str(value).upper(), None
    if isinstance(value, (int, float)):
        if "%" in str(getattr(cell, "number_format", "")):
            return f"{value * 100:.10g}%", None  # adding up percents says nothing
        return f"{value:.15g}", float(value)
    if isinstance(value, datetime):
        return f"{value:%Y-%m-%d}" if value.time() == time() else f"{value:%Y-%m-%d %H:%M}", None
    if isinstance(value, (date, time, timedelta)):
        return str(value), None
    return str(value), None


def _number(text: str) -> float | None:
    """For CSV, where everything is text. Long digits and a zero in front are an ID, not an amount."""
    bare = re.sub(r"^(-?)[₹$€£]\s*", r"\1", text.strip()).replace(",", "")
    if not re.fullmatch(r"-?\d{1,15}(\.\d+)?", bare) or re.match(r"-?0\d", bare):
        return None
    return float(bare)


class _Columns:
    """What each column adds up to."""

    def __init__(self, headings: list[str]) -> None:
        self.headings = headings
        self.found: dict[int, list[float]] = {}  # how many, sum, lowest, highest
        self.totals = 0

    def add(self, cells: list[tuple[str, float | None]]) -> None:
        if _TOTAL.match(next((c for c, _ in cells if c.strip()), "")):
            self.totals += 1
            return
        for i, (_, number) in enumerate(cells):
            if number is None:
                continue
            seen = self.found.setdefault(i, [0, 0.0, number, number])
            self.found[i] = [seen[0] + 1, seen[1] + number, min(seen[2], number), max(seen[3], number)]

    def words(self) -> list[str]:
        lines = [
            f"- {(self.headings[i] if i < len(self.headings) else '') or f'column {i + 1}'}: {n:.0f} numbers, sum {total:,.10g}, lowest {low:,.10g}, highest {high:,.10g}"
            for i, (n, total, low, high) in sorted(self.found.items())
        ]
        if lines and self.totals:
            lines.append(f"({self.totals} total rows are not counted in these.)")
        return lines


def _sheet(name: str, rows: Iterator[list[tuple[str, float | None]]], about: list[str]) -> Section:
    where = f"[{name}]"
    filled = ((n, r) for n, r in enumerate(rows, 1) if any(c.strip() for c, _ in r))
    first = next(filled, None)
    if first is None:
        about.append(f"{where} is empty.")
        return where, []
    # Often a title stands above the table. The headings are the first row of the first few that is as wide as they get.
    start = [first] + [r for _, r in zip(range(7), filled, strict=False)]

    def width(row) -> int:
        return sum(bool(c.strip()) for c, _ in row[1])

    widest = max(map(width, start))
    at = next(i for i, r in enumerate(start) if width(r) >= max(widest * 0.7, 1))
    headings = [_one_line(c) for c, _ in start[at][1]]
    columns = _Columns(headings)

    def lines() -> Iterator[str]:
        count = 0
        for i, (n, row) in enumerate(start):
            if i > at:
                columns.add(row)
                count += 1
            if i != at:
                yield f"{n}: {_row([c for c, _ in row])}"
        for n, row in filled:
            columns.add(row)
            count += 1
            yield f"{n}: {_row([c for c, _ in row])}"
        about.append("\n".join([f"{where} {count} rows below the headings: {_row(headings)}", *columns.words()]))

    return f"{where} row number: {_row(headings)}", lines()


def _trim(row: list[tuple[str, float | None]]) -> list[tuple[str, float | None]]:
    row = row[:MOST_COLUMNS]
    while row and not row[-1][0].strip():
        row.pop()
    return row


def read_xlsx(data: bytes, about: list[str]) -> Iterator[Section]:
    from openpyxl import load_workbook

    book = load_workbook(BytesIO(data), read_only=True, data_only=True, keep_links=False)
    for sheet in book.worksheets:
        sheet.reset_dimensions()  # some programs write the wrong size, and rows would be lost
        hidden = "" if sheet.sheet_state == "visible" else ", hidden"
        yield _sheet(f"Sheet “{sheet.title}”{hidden}", (_trim([_cell(c) for c in row]) for row in sheet.iter_rows()), about)


def read_csv(data: bytes, about: list[str]) -> Iterator[Section]:
    text = decode(data) or ""
    try:
        kind = csv.Sniffer().sniff(text[:20_000], ",;\t|")
    except csv.Error:
        kind = csv.excel
    csv.field_size_limit(MOST_CHARS)
    rows = csv.reader(StringIO(text, newline=""), kind)
    yield _sheet("Table", (_trim([(c, _number(c)) for c in row]) for row in rows), about)


def decode(data: bytes) -> str | None:
    """None when it isn't text."""
    if data.startswith((b"\xff\xfe", b"\xfe\xff")):
        kinds = ["utf-16"]
    elif b"\x00" in data:
        return None
    else:
        kinds = ["utf-8-sig", "cp1252", "latin-1"]
    for kind in kinds:
        try:
            text = data.decode(kind)
        except UnicodeDecodeError:
            continue
        odd = sum(1 for c in text[:20_000] if ord(c) < 32 and c not in "\r\n\t\f")
        return text if odd * 100 <= len(text[:20_000]) else None
    return None


# ---------- Word ----------

_W = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"
_FALLBACK = "{http://schemas.openxmlformats.org/markup-compatibility/2006}Fallback"


def _words(node) -> str:
    """All its text, with what was added under Track Changes. The library's own .text leaves that out."""
    if node.tag == _FALLBACK or node.tag == f"{_W}del":  # a second copy of a text box, or deleted text
        return ""
    if node.tag == f"{_W}t":
        return node.text or ""
    if node.tag in (f"{_W}tab", f"{_W}br", f"{_W}cr"):
        return " "
    inside = "".join(_words(child) for child in node if isinstance(child.tag, str))
    return f"{inside} " if node.tag == f"{_W}p" else inside


def _blocks(node) -> Iterator:
    for child in node:
        if child.tag in (f"{_W}p", f"{_W}tbl"):
            yield child
        elif child.tag in (f"{_W}sdt", f"{_W}sdtContent", f"{_W}ins", f"{_W}customXml"):  # what a form or template puts around text
            yield from _blocks(child)


def read_docx(data: bytes, about: list[str]) -> Iterator[Section]:
    from docx import Document

    document = Document(BytesIO(data))
    styles = {s.style_id: s.name or "" for s in document.styles}
    sections: list[tuple[str, list[str]]] = [("", [])]
    titles: list[str] = []
    for block in _blocks(document.element.body):
        if block.tag == f"{_W}tbl":
            for row in block.iter(f"{_W}tr"):
                if next(row.iterancestors(f"{_W}tbl")) is block:  # a table inside a cell is read with its cell
                    sections[-1][1].append(_row([_words(c) for c in row.iter(f"{_W}tc") if next(c.iterancestors(f"{_W}tr")) is row]))
            continue
        text = _one_line(_words(block))
        if not text:
            continue
        style = block.find(f"{_W}pPr/{_W}pStyle")
        name = styles.get(style.get(f"{_W}val"), "") if style is not None else ""
        if name.startswith(("Heading", "Title")):
            titles.append(text)
            sections.append((f"[{text[:150]}]", []))
        else:
            sections[-1][1].append(f"- {text}" if name.startswith("List") or block.find(f"{_W}pPr/{_W}numPr") is not None else text)
    for n, note in enumerate(_notes(document), 1):
        if n == 1:
            sections.append(("[Footnotes]", []))
        sections[-1][1].append(note)
    if titles:
        about.append("Its headings: " + "; ".join(titles))
    yield from sections


def _notes(document) -> Iterator[str]:
    from lxml import etree

    for part in document.part.related_parts.values():
        if str(part.partname) in ("/word/footnotes.xml", "/word/endnotes.xml"):
            root = etree.fromstring(part.blob, etree.XMLParser(resolve_entities=False, no_network=True))
            yield from filter(None, (_one_line(_words(note)) for note in root))


# ---------- PowerPoint ----------


def _shapes(shapes) -> Iterator:
    for shape in shapes:
        if hasattr(shape, "shapes"):  # a group
            yield from _shapes(shape.shapes)
        else:
            yield shape


def _shape_lines(shape) -> Iterator[str]:
    if getattr(shape, "has_table", False) and shape.has_table:
        for row in shape.table.rows:
            yield _row([c.text for c in row.cells])
    elif getattr(shape, "has_chart", False) and shape.has_chart:
        for plot in shape.chart.plots:
            names = [str(c) for c in plot.categories]
            for series in plot.series:
                values = ", ".join(f"{n} = {v:.10g}" for n, v in zip(names, series.values, strict=False) if v is not None)
                yield f"Chart, {series.name}: {values}"
    elif shape.has_text_frame:
        yield from filter(None, (_one_line(p.text) for p in shape.text_frame.paragraphs))


def read_pptx(data: bytes, about: list[str]) -> Iterator[Section]:
    from pptx import Presentation

    titles = []
    for n, slide in enumerate(Presentation(BytesIO(data)).slides, 1):
        title = slide.shapes.title
        name = _one_line(title.text_frame.text) if title is not None else ""
        titles.append(f"{n}. {name or '(no title)'}")
        lines = []
        for shape in _shapes(slide.shapes):
            if title is None or shape.shape_id != title.shape_id:
                try:
                    lines += _shape_lines(shape)
                except (KeyError, AttributeError, ValueError, NotImplementedError):  # a kind of chart it doesn't know
                    lines.append("(A chart that could not be read.)")
        if slide.has_notes_slide and slide.notes_slide.notes_text_frame is not None:
            if notes := _one_line(slide.notes_slide.notes_text_frame.text):
                lines.append(f"Speaker notes: {notes}")
        yield f"[Slide {n}{': ' + name if name else ''}]", lines or ["(No text. It may be a picture.)"]
    about.append(f"{len(titles)} slides: " + "; ".join(titles))


# ---------- all of them ----------


def split(sections: Iterable[Section]) -> list[list[str]]:
    """In small parts, none over two sections."""
    parts, room = [], MOST_CHARS
    for heading, lines in sections:
        heading, held, size = heading[:1000], [], 0
        for line in lines:
            if room > 0:
                for piece in (line[i:i + PART_CHARS] for i in range(0, len(line), PART_CHARS)):
                    if held and size + len(piece) > PART_CHARS:
                        parts.append([heading, "\n".join(held)])
                        held, size = [], 0
                    held.append(piece)
                    size += len(piece) + 1
                    room -= len(piece) + 1
                if room <= 0:
                    held.append(CUT)
            # Past the end the lines are still read, for the sums and the count of rows.
        if held or (heading and room > 0):
            parts.append([heading, "\n".join(held)])
    return parts


READERS = {"docx": read_docx, "xlsx": read_xlsx, "pptx": read_pptx, "csv": read_csv}


def look_inside(kind: str, data: bytes) -> dict:
    if kind != "csv":
        with zipfile.ZipFile(BytesIO(data)) as packed:
            if sum(i.file_size for i in packed.infolist()) > MOST_UNPACKED:
                raise ValueError("it unpacks to too much")
    about: list[str] = []
    parts = split(READERS[kind](data, about))
    told = "\n".join(about)
    told = told if len(told) <= MOST_ABOUT else f"{told[:MOST_ABOUT]}…"
    clean = lambda s: s.replace("\x00", "").encode("utf-8", "replace").decode()  # noqa: E731
    return {"about": clean(told), "parts": [[clean(h), clean(t)] for h, t in parts]}


def main() -> None:
    resource.setrlimit(resource.RLIMIT_CPU, (30, 30))
    if sys.platform == "linux":
        resource.setrlimit(resource.RLIMIT_AS, (1 << 30, 1 << 30))
    print(json.dumps(look_inside(sys.argv[1], sys.stdin.buffer.read())))


if __name__ == "__main__":
    main()
