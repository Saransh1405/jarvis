"""Reads one Word, Excel, PowerPoint or CSV file, in a process of its own, like pdf.py.

python office.py <docx|xlsx|pptx|csv>  <  file  ->  {"about": "...", "parts": [["heading", "text"], ...]}

With {"column": ...} after the kind it adds up a sheet instead, see add_up.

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


def _currency(number_format: str) -> str:
    """₹ from "₹"#,##0 or [$₹-4009]#,##0. A [$-409] is only a language."""
    m = re.search(r"\[\$([^\]-]+)|([₹$€£¥])|\b(Rs\.?|INR|USD|EUR|GBP|AED)(?![A-Za-z])", re.sub(r"\[\$-[^\]]*\]", "", number_format))
    sign = (m[1] or m[2] or m[3]).strip() if m else ""
    return f"{sign} " if sign[-1:].isalpha() else sign


def money(sign: str, number: float, digits: int) -> str:
    sign = f"{sign} " if sign[-1:].isalpha() else sign
    return f"{'-' if number < 0 else ''}{sign}{abs(number):,.{digits}g}"


def _signs(cells: Iterable[str]) -> str:
    """The currency these number cells show. "₹, $" when they differ."""
    found = {m[1].strip(): None for c in cells if (m := re.match(r"-?([^\d\s.,-][^\d,-]*)\d", c.strip()))}
    return ", ".join(found)


def _cell(cell) -> tuple[str, float | None]:
    """(as people see it, its number)"""
    value = cell.value
    if value is None:
        return "", None
    if isinstance(value, bool):
        return str(value).upper(), None
    if isinstance(value, (int, float)):
        look = str(getattr(cell, "number_format", ""))
        if "%" in look:
            return f"{value * 100:.10g}%", None  # adding up percents says nothing
        return f"{'-' if value < 0 else ''}{_currency(look)}{abs(value):.15g}", float(value)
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
        self.signs: dict[int, dict[str, None]] = {}
        self.totals = 0

    def add(self, cells: list[tuple[str, float | None]]) -> None:
        if _TOTAL.match(next((c for c, _ in cells if c.strip()), "")):
            self.totals += 1
            return
        for i, (shown, number) in enumerate(cells):
            if number is None:
                continue
            if sign := _signs([shown]):
                self.signs.setdefault(i, {})[sign] = None
            seen = self.found.setdefault(i, [0, 0.0, number, number])
            self.found[i] = [seen[0] + 1, seen[1] + number, min(seen[2], number), max(seen[3], number)]

    def words(self) -> list[str]:
        def one(i: int, number: float) -> str:
            signs = [*self.signs.get(i, ())]
            return money(signs[0] if len(signs) == 1 else "", number, 10)

        lines = [
            f"- {(self.headings[i] if i < len(self.headings) else '') or f'column {i + 1}'}: {n:.0f} numbers, sum {one(i, total)}, lowest {one(i, low)}, highest {one(i, high)}"
            + (f" (it mixes {' and '.join(self.signs[i])}, so the sum means nothing)" if len(self.signs.get(i, ())) > 1 else "")
            for i, (n, total, low, high) in sorted(self.found.items())
        ]
        if lines and self.totals:
            lines.append(f"({self.totals} total rows are not counted in these.)")
        return lines


Row = list[tuple[str, float | None]]


def _table(rows: Iterable[Row]) -> tuple[list[str], Iterator[tuple[int, Row, bool]]]:
    """(the headings, each filled row: its number, its cells, whether it is under the headings)"""
    filled = ((n, r) for n, r in enumerate(rows, 1) if any(c.strip() for c, _ in r))
    # Often a title stands above the table. The headings are the first row of the first few that is as wide as they get.
    start = [r for _, r in zip(range(8), filled, strict=False)]
    if not start:
        return [], iter(())

    def width(row) -> int:
        return sum(bool(c.strip()) for c, _ in row[1])

    widest = max(map(width, start))
    at = next(i for i, r in enumerate(start) if width(r) >= max(widest * 0.7, 1))

    def all_rows() -> Iterator[tuple[int, Row, bool]]:
        for i, (n, row) in enumerate(start):
            if i != at:
                yield n, row, i > at
        for n, row in filled:
            yield n, row, True

    return [_one_line(c) for c, _ in start[at][1]], all_rows()


def _sheet(name: str, rows: Iterable[Row], about: list[str]) -> Section:
    where = f"[{name}]"
    headings, filled = _table(rows)
    if not headings:
        about.append(f"{where} is empty.")
        return where, []
    columns = _Columns(headings)

    def lines() -> Iterator[str]:
        count = 0
        for n, row, under in filled:
            if under:
                columns.add(row)
                count += 1
            yield f"{n}: {_row([c for c, _ in row])}"
        about.append("\n".join([f"{where} {count} rows below the headings: {_row(headings)}", *columns.words()]))

    return f"{where} row number: {_row(headings)}", lines()


MOST_GROUPS = 60


def _with_sign(cell: tuple[str, float | None], wanted: str) -> list[str]:
    """250 also finds ₹250."""
    return [_one_line(cell[0]).casefold()] if cell[1] is not None and f"{cell[1]:.15g}" == wanted.replace(",", "") else []


def add_up(sheets: Iterable[tuple[str, Iterable[Row]]], ask: dict) -> dict:
    """ask = {"column", "by", "where", "equals"}, headings and a value. No column = only count the rows. Every row is read.

    {"error"} or {"sheet", "rows", "groups": [[name, how many rows, sum or None], ...], "more": groups left out, "currency": "₹"}
    currency is empty when no cell shows one, and "₹, $" when they differ."""
    wanted = {k: _one_line(str(ask.get(k) or "")).casefold() for k in ("column", "by", "where", "equals")}
    seen = []
    for name, rows in sheets:
        headings, filled = _table(rows)
        places = {h.casefold(): i for i, h in reversed([*enumerate(headings)]) if h}
        if not places or any(wanted[k] and wanted[k] not in places for k in ("column", "by", "where")):
            seen.append(f"{name}: {', '.join(h for h in headings if h) or 'empty'}")
            continue
        column, by, where = (places.get(wanted[k]) for k in ("column", "by", "where"))
        groups: dict[str, list] = {}
        numbers = count = 0
        signs: dict[str, None] = {}
        for _, row, under in filled:
            if not under or _TOTAL.match(next((c for c, _ in row if c.strip()), "")):
                continue

            def cell(i):
                return row[i] if i is not None and i < len(row) else ("", None)  # noqa: B023

            if where is not None and _one_line(cell(where)[0]).casefold() not in (wanted["equals"], *_with_sign(cell(where), wanted["equals"])):
                continue
            count += 1
            group = groups.setdefault(_one_line(cell(by)[0])[:100] or "(empty)" if by is not None else "", [0, 0.0])
            group[0] += 1
            if (number := cell(column)[1]) is not None:
                numbers += 1
                group[1] += number
                if sign := _signs([cell(column)[0]]):
                    signs[sign] = None
        if column is not None and count and not numbers:
            return {"error": f"“{ask['column']}” has no numbers in it."}
        if len(groups) > MOST_GROUPS and all(re.match(r"\d{4}-\d\d-\d\d", g) for g in groups if g != "(empty)"):
            months: dict[str, list] = {}  # too many days
            for g, (n, total) in groups.items():
                month = months.setdefault(g[:7] if g != "(empty)" else g, [0, 0.0])
                month[0], month[1] = month[0] + n, month[1] + total
            groups = months
        found = [[g, n, float(f"{total:.12g}") if column is not None else None] for g, (n, total) in groups.items()]
        found.sort(key=lambda g: -(g[2] if g[2] is not None else g[1]))
        return {"sheet": name, "rows": count, "groups": found[:MOST_GROUPS], "more": max(len(found) - MOST_GROUPS, 0), "currency": ", ".join(signs)}
    return {"error": "No sheet has those columns. The columns are: " + "; ".join(seen)[:3000]}


def _trim(row: Row) -> Row:
    row = row[:MOST_COLUMNS]
    while row and not row[-1][0].strip():
        row.pop()
    return row


def _xlsx_rows(data: bytes) -> Iterator[tuple[str, Iterator[Row]]]:
    from openpyxl import load_workbook

    book = load_workbook(BytesIO(data), read_only=True, data_only=True, keep_links=False)
    for sheet in book.worksheets:
        sheet.reset_dimensions()  # some programs write the wrong size, and rows would be lost
        hidden = "" if sheet.sheet_state == "visible" else ", hidden"
        yield f"Sheet “{sheet.title}”{hidden}", (_trim([_cell(c) for c in row]) for row in sheet.iter_rows())


def read_xlsx(data: bytes, about: list[str]) -> Iterator[Section]:
    for name, rows in _xlsx_rows(data):
        yield _sheet(name, rows, about)


def _csv_rows(data: bytes) -> Iterator[tuple[str, Iterator[Row]]]:
    text = decode(data) or ""
    try:
        kind = csv.Sniffer().sniff(text[:20_000], ",;\t|")
    except csv.Error:
        kind = csv.excel
    csv.field_size_limit(MOST_CHARS)
    rows = csv.reader(StringIO(text, newline=""), kind)
    yield "Table", (_trim([(c, _number(c)) for c in row]) for row in rows)


def read_csv(data: bytes, about: list[str]) -> Iterator[Section]:
    for name, rows in _csv_rows(data):
        yield _sheet(name, rows, about)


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


def look_inside(kind: str, data: bytes, ask: dict | None = None) -> dict:
    """ask = see add_up. Otherwise everything it says."""
    if kind != "csv":
        with zipfile.ZipFile(BytesIO(data)) as packed:
            if sum(i.file_size for i in packed.infolist()) > MOST_UNPACKED:
                raise ValueError("it unpacks to too much")
    if ask:
        return add_up((_csv_rows if kind == "csv" else _xlsx_rows)(data), ask)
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
    print(json.dumps(look_inside(sys.argv[1], sys.stdin.buffer.read(), json.loads(sys.argv[2]) if len(sys.argv) > 2 else None)))


if __name__ == "__main__":
    main()
