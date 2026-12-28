"""Write a PowerPoint file, on the real title and text places, so it can be edited like any other."""

from io import BytesIO

from pptx import Presentation
from pptx.dml.color import RGBColor
from pptx.enum.text import MSO_ANCHOR, PP_ALIGN
from pptx.opc.constants import RELATIONSHIP_TYPE
from pptx.oxml.xmlchemy import OxmlElement
from pptx.oxml.ns import qn
from pptx.util import Mm, Pt

from jarvis_ai.office.text import MakeError, Runs, plain, read_inline

INK, WHITE, NAVY, SOFT, BLUE = (RGBColor.from_string(c) for c in ("1F2937", "FFFFFF", "14213D", "C7D2E8", "1D4ED8"))
WIDE, HIGH, EDGE = 338.7, 190.5, 20  # mm
MOST_SLIDES, MOST_POINTS, MOST_CHARS, MOST_ROWS, MOST_COLUMNS = 40, 8, 750, 10, 6


def _fill(frame, lines: list[Runs], size: float, color, gap: float = 0, bold: bool = False, left: bool = False) -> None:
    frame.word_wrap = True
    for n, runs in enumerate(lines):
        paragraph = frame.paragraphs[0] if n == 0 else frame.add_paragraph()
        paragraph.space_after = Pt(gap)
        if left:
            paragraph.alignment = PP_ALIGN.LEFT
        for r in runs:
            run = paragraph.add_run()
            run.text = r.text
            run.font.size, run.font.color.rgb = Pt(size), BLUE if r.link else color
            run.font.bold, run.font.italic = r.bold or bold, r.italic or None
            if r.link:
                run.hyperlink.address = r.link


def _place(shape, x: float, y: float, w: float, h: float) -> None:
    shape.left, shape.top, shape.width, shape.height = Mm(x), Mm(y), Mm(w), Mm(h)


def _table(slide, rows: list[list[Runs]], top: float = 48) -> None:
    columns = len(rows[0])
    shape = slide.shapes.add_table(len(rows), columns, Mm(EDGE), Mm(top), Mm(WIDE - 2 * EDGE), Mm(11 * len(rows)))
    size = 16 if len(rows) <= 6 and columns <= 4 else 13
    longest = [max(min(len(plain(r[i])), 40) for r in rows) + 6 for i in range(columns)]
    for i, long in enumerate(longest):
        shape.table.columns[i].width = Mm((WIDE - 2 * EDGE) * long / sum(longest))
    for n, row in enumerate(rows):
        for i, runs in enumerate(row):
            cell = shape.table.cell(n, i)
            cell.vertical_anchor = MSO_ANCHOR.MIDDLE
            cell.fill.solid()
            cell.fill.fore_color.rgb = NAVY if n == 0 else RGBColor.from_string("F3F6FB" if n % 2 else "FFFFFF")
            _fill(cell.text_frame, [runs], size, WHITE if n == 0 else INK, bold=n == 0)


def _index(deck) -> None:
    """What the library leaves out of the file's index. Apple's viewer hangs on notes that aren't in it."""
    root = deck.part._element
    root.find(qn("p:sldSz")).attrib.pop("type", None)  # says 4:3
    notes = next((r for r in deck.part.rels.values() if r.reltype == RELATIONSHIP_TYPE.NOTES_MASTER), None)
    if notes is not None and root.find(qn("p:notesMasterIdLst")) is None:
        listed = OxmlElement("p:notesMasterIdLst")
        listed.append(OxmlElement("p:notesMasterId"))
        listed[0].set(qn("r:id"), notes.rId)
        root.find(qn("p:sldMasterIdLst")).addnext(listed)


def _title_slide(deck, layout, title: str, subtitle: str):
    first = deck.slides.add_slide(layout)
    first.background.fill.solid()
    first.background.fill.fore_color.rgb = NAVY
    first.shapes.title.text_frame.vertical_anchor = MSO_ANCHOR.BOTTOM
    _fill(first.shapes.title.text_frame, [read_inline(title)], 40 if len(title) <= 60 else 30, WHITE, bold=True, left=True)
    if subtitle:
        _fill(first.placeholders[1].text_frame, [read_inline(subtitle)], 20, SOFT, left=True)
    else:
        first.placeholders[1]._element.getparent().remove(first.placeholders[1]._element)
    return first


def write_slides(title: str, slides: list[dict]) -> bytes:
    """slides = [{"title", "subtitle", "points": ["..."], "table": [["heading", ...], ["cell", ...]], "notes"}]

    Each one is a slide and none is added, so a model that was asked for four just gives four. The first is the title slide,
    unless it has points or a table."""
    slides = [s for s in slides if any(s.get(k) for k in ("title", "points", "table"))]  # some models end with an empty one
    if not slides or len(slides) > MOST_SLIDES:
        raise MakeError(f"Give between 1 and {MOST_SLIDES} slides.")
    deck = Presentation()
    deck.slide_width, deck.slide_height = Mm(WIDE), Mm(HIGH)
    deck.core_properties.title, deck.core_properties.author = title, "Jarvis"
    opening, body, only_title = (deck.slide_layouts[i] for i in (0, 1, 5))
    # The places come from a 4:3 design. Moved here, they are right on new slides too.
    for layout in deck.slide_layouts:
        for shape in [*layout.placeholders]:
            kind = shape.placeholder_format.idx
            if layout is opening and kind in (0, 1):
                _place(shape, EDGE, 62 if kind == 0 else 108, WIDE - 2 * EDGE, 42 if kind == 0 else 26)
            elif layout in (body, only_title) and kind in (0, 1):
                _place(shape, EDGE, 16 if kind == 0 else 48, WIDE - 2 * EDGE, 24 if kind == 0 else 122)

    for n, given in enumerate(slides, 1):
        name = str(given.get("title") or "").strip()
        points = [read_inline(str(p)) for p in given.get("points") or [] if str(p).strip()]
        table = [[read_inline("" if c is None else str(c)) for c in row] for row in given.get("table") or [] if isinstance(row, list)]
        if not name or len(name) > 110:
            raise MakeError(f"Slide {n} needs a title of up to 110 characters.")
        chars = sum(len(plain(p)) for p in points)
        if points and table and (len(points) > 3 or chars > 240 or len(table) > 6):
            raise MakeError(f"Slide {n} is too full: beside a table of up to 6 rows only 3 short points fit. Drop some points.")
        if len(points) > MOST_POINTS or chars > MOST_CHARS:
            raise MakeError(f"Slide {n} is too full: up to {MOST_POINTS} points and {MOST_CHARS} characters fit. Shorten it or split it in two.")
        if table and (len(table) > MOST_ROWS or not 1 <= len(table[0]) <= MOST_COLUMNS or len({len(r) for r in table}) > 1):
            raise MakeError(f"Slide {n}: a table may have up to {MOST_ROWS} rows with the heading, {MOST_COLUMNS} columns, and as many cells in every row.")
        if any(plain(c).startswith("=") for row in table for c in row):
            raise MakeError(f"Slide {n}: formulas don’t work on slides. Write the values.")
        if any(len(plain(c)) > 90 for row in table for c in row):
            raise MakeError(f"Slide {n}: keep each table cell under 90 characters.")
        if n == 1 and not points and not table:
            slide = _title_slide(deck, opening, name, str(given.get("subtitle") or "").strip())
        else:
            slide = deck.slides.add_slide(body if points else only_title)
            slide.shapes.title.text_frame.vertical_anchor = MSO_ANCHOR.MIDDLE
            _fill(slide.shapes.title.text_frame, [read_inline(name)], 30 if len(name) <= 55 else 24, INK, bold=True, left=True)
        if points:
            size = 18 if table else 24 if chars <= 280 and len(points) <= 5 else 20 if chars <= 480 else 17
            _fill(slide.placeholders[1].text_frame, points, size, INK, gap=size / 2)
        if table:
            if points:
                _place(slide.placeholders[1], EDGE, 44, WIDE - 2 * EDGE, 46)
            _table(slide, table, 96 if points else 48)
        if notes := str(given.get("notes") or "").strip():
            slide.notes_slide.notes_text_frame.text = notes
    _index(deck)
    out = BytesIO()
    deck.save(out)
    return out.getvalue()
