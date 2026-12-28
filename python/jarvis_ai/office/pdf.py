"""Write a PDF. Its letters come from our own font, so it looks the same everywhere."""

import logging
import unicodedata
from functools import cache
from pathlib import Path

from fontTools.ttLib import TTFont
from fpdf import FPDF
from fpdf.enums import TableBordersLayout
from fpdf.fonts import FontFace

from jarvis_ai.office.text import Block, MakeError, Run, Runs, plain

logging.getLogger("fontTools").setLevel(logging.WARNING)  # it reports every part of the font
FONTS = Path(__file__).with_name("fonts")
STYLES = {"": "Regular", "B": "Bold", "I": "Italic", "BI": "BoldItalic"}
INK, BLUE, GREY = (31, 41, 55), (29, 78, 216), (107, 114, 128)
_SIZES = {1: 20, 2: 15, 3: 12.5}
MOST_COLUMNS = 8
_INSTEAD = str.maketrans({
    "→": "->", "←": "<-", "⇒": "=>", "≥": ">=", "≤": "<=", "≠": "!=", "≈": "~", "−": "-", "✓": "Yes", "✔": "Yes", "✅": "Yes",
    "✗": "No", "✘": "No", "❌": "No", "☐": "[ ]", "☑": "[x]", "●": "•", "▪": "•", "\t": "    ", "\u00a0": " ", "\u202f": " ", "\u2011": "-",
})


@cache
def _letters() -> frozenset[int]:
    with TTFont(FONTS / "NotoSans-Regular.ttf", lazy=True) as font:
        return frozenset(font.getBestCmap())


def _fits(text: str) -> str:
    """The text in letters the font has. Small pictures are left out; a missing letter is a problem."""
    text = text.translate(_INSTEAD)
    missing = {c for c in text if ord(c) not in _letters() and c != "\n"}
    if lost := [c for c in missing if unicodedata.category(c)[0] in "LN"]:
        raise MakeError(f"A PDF can’t show these letters here: {''.join(sorted(lost)[:10])}. Make a Word file (docx) instead, which can.")
    return "".join(c for c in text if c not in missing)


class _Page(FPDF):
    def footer(self) -> None:
        self.set_y(-14)
        self.set_font("Noto", size=8.5)
        self.set_text_color(*GREY)
        self.cell(0, 6, f"{self.page_no()} / {{nb}}", align="R")


def _write(pdf: FPDF, runs: Runs, size: float, style: str = "", color=INK) -> None:
    height = size * 0.53
    for r in runs:
        both = ("B" if r.bold or "B" in style else "") + ("I" if r.italic or "I" in style else "")
        pdf.set_font("Noto", both, size)
        pdf.set_text_color(*(BLUE if r.link else color))
        pdf.write(height, _fits(r.text), r.link)
    pdf.ln(height)


def _table(pdf: FPDF, block: Block) -> None:
    columns = len(block.rows[0])
    if columns > MOST_COLUMNS:
        raise MakeError(f"A table in a PDF can have up to {MOST_COLUMNS} columns, and one has {columns}. Use fewer, or make a spreadsheet.")
    rows = [[_fits(plain(c)) for c in row] for row in block.rows]
    # Wide enough for what is in it, but no column takes everything.
    widths = [min(max(max((len(line) for r in rows for line in r[i].split("\n")), default=1), 6), 45) for i in range(columns)]
    pdf.set_font("Noto", size=9.5)
    pdf.set_text_color(*INK)
    pdf.set_draw_color(203, 213, 225)
    heading = FontFace(emphasis="BOLD", fill_color=(232, 238, 249))
    with pdf.table(
        col_widths=widths, text_align=["RIGHT" if r else "LEFT" for r in block.right], headings_style=heading,
        line_height=5.4, padding=(1.4, 2), borders_layout=TableBordersLayout.ALL,
    ) as table:
        for texts, cells in zip(rows, block.rows, strict=True):
            line = table.row()
            for text, runs in zip(texts, cells, strict=True):
                links = {r.link for r in runs}
                line.cell(text, link=links.pop() if len(links) == 1 else None)
    pdf.ln(4)


def write_pdf(title: str, blocks: list[Block]) -> bytes:
    pdf = _Page(format="A4")
    pdf.set_margins(20, 20)
    pdf.set_auto_page_break(True, 20)
    for style, name in STYLES.items():
        pdf.add_font("Noto", style, FONTS / f"NotoSans-{name}.ttf")
    pdf.set_text_shaping(True)  # Hindi needs its letters joined
    pdf.set_title(title)
    pdf.set_creator("Jarvis")
    pdf.add_page()
    left = pdf.l_margin
    for block in blocks:
        match block.kind:
            case "heading":
                size = _SIZES[min(block.level, 3)]
                if pdf.get_y() > pdf.t_margin:
                    pdf.ln(3)
                if pdf.will_page_break(30):  # never alone at the foot of a page
                    pdf.add_page()
                _write(pdf, block.runs, size, "B")
                pdf.ln(1.5)
            case "item":
                indent = left + 7 * min(block.level, 4)
                height = 11 * 0.53
                if pdf.will_page_break(height):
                    pdf.add_page()
                pdf.set_font("Noto", size=11)
                pdf.set_text_color(*INK)
                pdf.set_x(indent - 7)
                pdf.cell(6, height, f"{block.number}." if block.number else "•", align="R")
                pdf.set_left_margin(indent)
                pdf.set_x(indent)
                _write(pdf, block.runs, 11)
                pdf.set_left_margin(left)
                pdf.ln(1)
            case "table":
                _table(pdf, block)
            case "line":
                pdf.ln(2)
                pdf.set_draw_color(203, 213, 225)
                pdf.line(left, pdf.get_y(), pdf.w - pdf.r_margin, pdf.get_y())
                pdf.ln(4)
            case _:
                deep = block.level if block.kind == "text" else max(block.level, 1)
                pdf.set_left_margin(left + 7 * min(deep, 4))
                pdf.set_x(pdf.l_margin)
                if block.kind == "code":
                    _write(pdf, [Run(r.text) for r in block.runs], 9.5, color=GREY)
                else:
                    _write(pdf, block.runs, 11, "I" if block.kind == "quote" else "")
                pdf.set_left_margin(left)
                pdf.ln(2.2)
        pdf.set_x(left)
    return bytes(pdf.output())
