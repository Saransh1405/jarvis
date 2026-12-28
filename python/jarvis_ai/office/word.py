"""Write a Word file."""

from copy import deepcopy
from datetime import datetime, timezone
from io import BytesIO

from docx import Document
from docx.enum.text import WD_ALIGN_PARAGRAPH
from docx.opc.constants import RELATIONSHIP_TYPE
from docx.oxml import OxmlElement
from docx.oxml.ns import qn
from docx.shared import Mm, Pt, RGBColor

from jarvis_ai.office.text import Block, Runs

INK, BLUE = RGBColor(0x1F, 0x29, 0x37), RGBColor(0x1D, 0x4E, 0xD8)
_SIZES = {1: 22, 2: 16, 3: 13}


def _element(name: str, **values: str):
    made = OxmlElement(name)
    for key, value in values.items():
        made.set(qn(f"w:{key}"), value)
    return made


def _write(paragraph, runs: Runs, bold: bool = False) -> None:
    for r in runs:
        run = paragraph.add_run(r.text)
        run.bold, run.italic = (r.bold or bold) or None, r.italic or None
        if r.link:
            run.font.color.rgb, run.font.underline = BLUE, True
            to = paragraph.part.relate_to(r.link, RELATIONSHIP_TYPE.HYPERLINK, is_external=True)
            link = OxmlElement("w:hyperlink")
            link.set(qn("r:id"), to)
            paragraph._p.append(link)
            link.append(run._r)


def _numbered_from(document, paragraph, start: int) -> int:
    """A numbered list of its own, or it carries on counting from the last one."""
    numbering = document.part.numbering_part.element
    style = numbering.num_having_numId(paragraph.style.element.pPr.numPr.numId.val)
    kinds = numbering.findall(qn("w:abstractNum"))
    like = next(k for k in kinds if k.get(qn("w:abstractNumId")) == str(style.abstractNumId.val))
    mine, number = deepcopy(like), max(int(k.get(qn("w:abstractNumId"))) for k in kinds) + 1
    mine.set(qn("w:abstractNumId"), str(number))
    for tied in [*mine.iter(qn("w:nsid"), qn("w:tmpl"), qn("w:pStyle"))]:  # what makes Word take it for the same list
        tied.getparent().remove(tied)
    mine.find(f"{qn('w:lvl')}/{qn('w:start')}").set(qn("w:val"), str(start))
    kinds[-1].addnext(mine)
    return numbering.add_num(number).numId


def _table(document, block: Block) -> None:
    table = document.add_table(rows=0, cols=len(block.rows[0]), style="Table Grid")
    width = table._tbl.tblPr.find(qn("w:tblW"))
    width.set(qn("w:type"), "pct")
    width.set(qn("w:w"), "5000")  # the whole width of the page
    for n, row in enumerate(block.rows):
        made = table.add_row()
        rules = made._tr.get_or_add_trPr()
        rules.append(_element("w:cantSplit"))
        if n == 0:
            rules.append(_element("w:tblHeader"))  # again at the top of each page
        for cell, runs, right in zip(made.cells, row, block.right, strict=False):
            paragraph = cell.paragraphs[0]
            paragraph.paragraph_format.space_after = Pt(2)
            paragraph.paragraph_format.space_before = Pt(2)
            _write(paragraph, runs, bold=n == 0)
            if right:
                paragraph.alignment = WD_ALIGN_PARAGRAPH.RIGHT
            if n == 0:
                cell._tc.get_or_add_tcPr().append(_element("w:shd", val="clear", color="auto", fill="E8EEF9"))
    document.add_paragraph().paragraph_format.space_after = Pt(0)


def write_word(title: str, blocks: list[Block]) -> bytes:
    document = Document()
    about = document.core_properties
    about.author, about.title, about.comments, about.created = "Jarvis", title, "", datetime.now(timezone.utc)
    page = document.sections[0]
    page.page_width, page.page_height = Mm(210), Mm(297)
    page.left_margin = page.right_margin = page.top_margin = page.bottom_margin = Mm(22)
    normal = document.styles["Normal"]
    normal.font.name, normal.font.size, normal.font.color.rgb = "Calibri", Pt(11), INK
    normal.paragraph_format.space_after = Pt(8)
    for level, size in _SIZES.items():
        style = document.styles[f"Heading {level}"]
        style.font.name, style.font.size, style.font.color.rgb = "Calibri", Pt(size), INK
        fonts = style.element.get_or_add_rPr().get_or_add_rFonts()
        for theme in ("asciiTheme", "hAnsiTheme", "eastAsiaTheme", "cstheme"):  # these would win over the name
            fonts.attrib.pop(qn(f"w:{theme}"), None)
        style.paragraph_format.space_before, style.paragraph_format.space_after = Pt(0 if level == 1 else 14), Pt(6)

    counts: dict[int, int] = {}  # the numbering in use at each depth
    for block in blocks:
        if block.kind != "item":
            if not (block.kind == "text" and block.level):  # a second paragraph inside an item
                counts = {}
        match block.kind:
            case "heading":
                _write(document.add_heading(level=min(block.level, 3)), block.runs)
            case "item":
                depth = min(block.level, 3)
                kind = "List Number" if block.number else "List Bullet"
                paragraph = document.add_paragraph(style=kind if depth == 1 else f"{kind} {depth}")
                paragraph.paragraph_format.space_after = Pt(3)
                counts = {k: v for k, v in counts.items() if k <= depth}
                if block.number:
                    if depth not in counts:
                        counts[depth] = _numbered_from(document, paragraph, block.number)
                    numbers = paragraph._p.get_or_add_pPr().get_or_add_numPr()
                    numbers.get_or_add_ilvl().val, numbers.get_or_add_numId().val = 0, counts[depth]
                else:
                    counts.pop(depth, None)
                _write(paragraph, block.runs)
            case "table":
                _table(document, block)
            case "line":
                rule = _element("w:pBdr")
                rule.append(_element("w:bottom", val="single", sz="6", space="1", color="CBD5E1"))
                document.add_paragraph()._p.get_or_add_pPr().append(rule)
            case _:
                paragraph = document.add_paragraph()
                if block.kind != "text" or block.level:
                    paragraph.paragraph_format.left_indent = Mm(8 * max(block.level, 1))
                _write(paragraph, block.runs)
                for run in paragraph.runs:
                    if block.kind == "code":
                        run.font.name, run.font.size = "Consolas", Pt(9.5)
                    elif block.kind == "quote":
                        run.italic = True
    out = BytesIO()
    document.save(out)
    return out.getvalue()
