"""Write an Excel file. The columns say what they hold, so numbers, money and dates are real ones."""

import ast
import re
from collections.abc import Callable
from datetime import datetime
from decimal import ROUND_HALF_UP, Decimal, InvalidOperation
from io import BytesIO

from xlsxwriter import Workbook
from xlsxwriter.utility import xl_cell_to_rowcol, xl_col_to_name

from jarvis_ai.office.text import MakeError

TYPES = ("text", "number", "money", "percent", "date")
MOST_TOLD = 25
MOST_SHEETS, MOST_ROWS, MOST_COLUMNS, MOST_CHARS = 10, 5000, 50, 32_000
NUMBER, NUMBER_PARTS = "#,##0", "#,##0.00"
# Only sums. Others can open web addresses, other files or programs.
FUNCTIONS = frozenset(
    "SUM AVERAGE MIN MAX COUNT COUNTA ROUND ROUNDUP ROUNDDOWN ABS INT MOD MEDIAN PRODUCT SUMPRODUCT IF IFERROR AND OR NOT "
    "SUMIF SUMIFS COUNTIF COUNTIFS AVERAGEIF VLOOKUP XLOOKUP INDEX MATCH TODAY YEAR MONTH DAY DATE EDATE DAYS PMT RANK STDEV".split()
)
_QUOTED = re.compile(r'"[^"]*"')
_HEADING = re.compile(r"\[([^\[\]]+)\]")
_WHOLE = re.compile(r"\b(SUM|AVERAGE|MIN|MAX|COUNT|MEDIAN)\(\s*\[([^\[\]]+)\]\s*\)", re.IGNORECASE)
_NAME = re.compile(r"[A-Za-z_][\w.]*(?=\s*\()")
_CELL = re.compile(r"\$?([A-Z]{1,3})\$?(\d+)(?::\$?([A-Z]{1,3})\$?(\d+))?")
def _round(value: float, places: float) -> float:
    step = Decimal(1).scaleb(-int(places))
    return float(Decimal(repr(value)).quantize(step, ROUND_HALF_UP))  # as Excel does, unlike round()


_RUNS: dict[str, Callable] = {"SUM": sum, "MIN": min, "MAX": max, "AVERAGE": lambda v: sum(v) / len(v), "COUNT": len}
_SIGNS: dict[type, Callable] = {ast.Add: lambda a, b: a + b, ast.Sub: lambda a, b: a - b, ast.Mult: lambda a, b: a * b, ast.Div: lambda a, b: a / b}

Cells = dict[tuple[int, int], object]


class _TooHard(Exception):
    """Excel works it out when the file opens."""


def _money(currency: str, parts: bool) -> str:
    sign = '"' + currency.replace('"', "") + '"'
    end = ".00" if parts else ""
    if currency == "₹":  # lakhs and crores
        return f"[>=10000000]{sign}##\\,##\\,##\\,##0{end};[>=100000]{sign}##\\,##\\,##0{end};{sign}##,##0{end}"
    return f"{sign}#,##0{end}"


def _number(text: str) -> float | int | None:
    """None when it isn't one. Reads 1,20,000 and ₹ 1,200.50 and (300)."""
    bare = re.sub(r"[\s,%]|^\W*(?:Rs\.?|INR|USD|EUR|GBP)|[₹$€£]", "", text.strip(), flags=re.IGNORECASE)
    if bare.startswith("(") and bare.endswith(")"):
        bare = f"-{bare[1:-1]}"
    if not re.fullmatch(r"[+-]?(?:\d+\.?\d*|\.\d+)", bare):
        return None
    value = float(bare)
    return int(value) if value.is_integer() and "." not in bare else value


def _date(text: str) -> datetime | None:
    try:
        return datetime.fromisoformat(text.strip()).replace(tzinfo=None)
    except ValueError:
        return None


def _check_formula(formula: str, where: str) -> None:
    bare = _QUOTED.sub("", formula)
    if bad := {n.upper() for n in _NAME.findall(bare)} - FUNCTIONS:
        raise MakeError(f"{where}: {', '.join(sorted(bad))} can’t be used in a formula here. Work the value out and write it instead.")
    if re.search(r"[\[\]|{}\\]|://", formula):
        raise MakeError(f"{where}: a formula may only use cells of this file.")


def _work_out(formula: str, cells: Cells) -> float:
    """The answer of a simple formula, so a phone that only shows the file has it too. Raises _TooHard or ZeroDivisionError."""
    if '"' in formula or "!" in formula or "^" in formula:
        raise _TooHard

    def one(row: int, col: int):
        value = cells.get((row, col))
        if value is not None and not isinstance(value, (int, float)):
            raise _TooHard
        return value

    def named(m: re.Match) -> str:
        r1, c1 = xl_cell_to_rowcol(m[1] + m[2])
        if not m[3]:
            return repr(one(r1, c1) or 0).join("()")
        r2, c2 = xl_cell_to_rowcol(m[3] + m[4])
        if (abs(r2 - r1) + 1) * (abs(c2 - c1) + 1) > MOST_ROWS * MOST_COLUMNS:
            raise _TooHard
        found = (one(r, c) for r in range(min(r1, r2), max(r1, r2) + 1) for c in range(min(c1, c2), max(c1, c2) + 1))
        return repr([v for v in found if v is not None])

    def value(node: ast.AST):
        match node:
            case ast.Constant(value=int() | float()):
                return node.value
            case ast.List():
                return [value(n) for n in node.elts]
            case ast.UnaryOp(op=ast.USub()):
                return -value(node.operand)
            case ast.BinOp() if type(node.op) in _SIGNS:
                a, b = value(node.left), value(node.right)
                if isinstance(a, list) or isinstance(b, list):
                    raise _TooHard
                return _SIGNS[type(node.op)](a, b)
            case ast.Call(func=ast.Name(id="ROUND"), args=[number, places]):
                return _round(value(number), value(places))
            case ast.Call(func=ast.Name(id=name)) if name in _RUNS:
                found = []
                for given in map(value, node.args):
                    found += given if isinstance(given, list) else [given]
                if not found and name != "SUM":
                    raise _TooHard
                return _RUNS[name](found)
        raise _TooHard

    try:
        answer = value(ast.parse(_CELL.sub(named, formula[1:].strip().upper()), mode="eval").body)
    except (SyntaxError, ValueError, TypeError, InvalidOperation, RecursionError, MemoryError, OverflowError):
        raise _TooHard from None
    if isinstance(answer, list):
        raise _TooHard
    return answer


def _column_formulas(name: str, columns: list[dict], kinds: list[str]) -> dict[int, str]:
    found = {}
    for i, c in enumerate(columns):
        formula = str(c.get("formula") or "").strip().lstrip("=")
        if not formula or kinds[i] in ("text", "date"):
            continue
        where, bare = f"“{name}”, column “{c.get('heading')}”", _HEADING.sub("", formula)
        if _CELL.search(_QUOTED.sub("", bare)) or bare == formula:
            raise MakeError(f"{where}: name the columns by their headings in its formula, such as =[Quantity]*[Rate], not by letters.")
        _check_formula(f"={bare}", where)
        found[i] = f"={formula}"
    return found


def _sheet_names(sheets: list[dict]) -> list[str]:
    names: list[str] = []
    for n, sheet in enumerate(sheets, 1):
        name = re.sub(r"[\[\]:*?/\\]", " ", str(sheet.get("name") or "")).strip(" '")[:28] or f"Sheet {n}"
        if name.casefold() in {x.casefold() for x in names}:
            name = f"{name[:26]} {n}"
        names.append(name)
    return names


def write_sheet(title: str, sheets: list[dict], shown: list[str] | None = None) -> bytes:
    """sheets = [{"name", "columns": [{"heading", "type", "currency", "total", "formula"}], "rows": [["cell", ...]]}]

    shown = filled with what our code worked out, for the model to read."""
    if not sheets or len(sheets) > MOST_SHEETS:
        raise MakeError(f"Give between 1 and {MOST_SHEETS} sheets.")
    out = BytesIO()
    book = Workbook(out, {"in_memory": True})
    book.set_properties({"title": title, "author": "Jarvis"})
    base = {"font_name": "Calibri", "font_size": 11, "valign": "top"}
    for name, sheet in zip(_sheet_names(sheets), sheets, strict=True):
        told = _write_one(book, base, name, sheet)
        if shown is not None and told:
            shown.append(told)
    book.close()
    return out.getvalue()


def _write_one(book: Workbook, base: dict, name: str, sheet: dict) -> str:
    """Returns the first rows, with the answers of the formulas, when it has any."""
    columns = [c if isinstance(c, dict) else {"heading": c} for c in sheet.get("columns") or []]
    rows = sheet.get("rows") or []
    if not columns or len(columns) > MOST_COLUMNS or len(rows) > MOST_ROWS:
        raise MakeError(f"“{name}” needs 1 to {MOST_COLUMNS} columns and up to {MOST_ROWS} rows.")
    kinds = [str(c.get("type") or "text") for c in columns]
    headings = [" ".join(str(c.get("heading") or "").split()) for c in columns]
    whole = _column_formulas(name, columns, kinds)
    if wrong := set(kinds) - set(TYPES):
        raise MakeError(f"“{name}”: there is no column type {wrong.pop()}. Use {', '.join(TYPES)}.")

    page = book.add_worksheet(name)
    page.freeze_panes(1, 0)
    page.set_landscape() if len(columns) > 6 else None
    page.set_paper(9)
    page.fit_to_pages(1, 0)
    page.repeat_rows(0)
    widths = [len(str(c.get("heading") or "")) + 2 for c in columns]
    for i, c in enumerate(columns):
        side = "left" if kinds[i] in ("text", "date") else "right"
        page.write_string(0, i, str(c.get("heading") or ""), book.add_format(base | {"bold": True, "bg_color": "#E8EEF9", "bottom": 1, "align": side, "text_wrap": True}))

    cells: Cells = {}
    formulas: dict[tuple[int, int], str] = {}
    for r, row in enumerate(rows, 1):
        for i, formula in whole.items():
            formulas[r, i] = _place(formula, headings, r + 1, len(rows) + 1, f"“{name}”, column “{headings[i]}”")
        if not isinstance(row, list) or len(row) > len(columns):
            raise MakeError(f"“{name}”, row {r + 1} must be a list of up to {len(columns)} cells, one for each column.")
        for i, cell in enumerate(row):
            text = "" if cell is None else str(cell)
            where = f"“{name}”, cell {xl_col_to_name(i)}{r + 1}"
            if len(text) > MOST_CHARS:
                raise MakeError(f"{where} is too long.")
            if not text.strip() or i in whole:
                continue
            if kinds[i] != "text" and text.lstrip().startswith("="):
                formulas[r, i] = _place(text.strip(), headings, r + 1, len(rows) + 1, where)
                _check_formula(formulas[r, i], where)
            elif kinds[i] == "date":
                cells[r, i] = _date(text) or text
            elif kinds[i] == "text" or text.strip().casefold() in ("-", "–", "—", "n/a", "na"):
                cells[r, i] = text
            elif (number := _number(text)) is None:
                raise MakeError(f"{where}: “{text[:40]}” is not a number. Leave the cell empty, or make the column text.")
            elif kinds[i] == "percent" and "%" not in text and number:
                raise MakeError(f"{where}: write a percent with its sign, such as 18%, so {text[:20]} can’t be misread.")
            else:
                cells[r, i] = number / 100 if kinds[i] == "percent" else number

    totals = [i for i, c in enumerate(columns) if c.get("total") is True and kinds[i] in ("number", "money") and rows]
    last = len(rows) + 1
    for i in totals:
        formulas[last, i] = f"=SUM({xl_col_to_name(i)}2:{xl_col_to_name(i)}{last})"
    answers = _answers(formulas, cells, name)

    for i, c in enumerate(columns):
        mine = [v for (_, col), v in (cells | answers).items() if col == i and isinstance(v, (int, float))]
        parts = any(round(v, 2) != round(v) for v in mine)
        shape = {
            "text": {"text_wrap": True}, "date": {"num_format": "d mmm yyyy", "align": "left"},
            "number": {"num_format": NUMBER_PARTS if parts else NUMBER},
            "money": {"num_format": _money(str(c.get("currency") or "₹")[:4], parts)},
            "percent": {"num_format": "0.0%" if any(round(v * 100, 4) % 1 for v in mine) else "0%"},
        }[kinds[i]]
        look = book.add_format(base | shape)
        total = book.add_format(base | shape | {"bold": True, "top": 1})
        for r in range(1, last + bool(totals)):
            style, value = total if r == last else look, cells.get((r, i))
            if (r, i) in formulas:
                page.write_formula(r, i, formulas[r, i], style, answers.get((r, i), ""))
            elif isinstance(value, datetime):
                page.write_datetime(r, i, value, style)
            elif isinstance(value, (int, float)):
                page.write_number(r, i, value, style)
            elif isinstance(value, str):  # never as a formula or a link
                page.write_string(r, i, value, style)
            elif r == last:
                page.write_string(r, i, "Total", style) if i == 0 else page.write_blank(r, i, None, style)
            shown = answers.get((r, i), value)
            wide = 12 if isinstance(shown, datetime) else len(f"{shown:,.2f}") + 3 if isinstance(shown, (int, float)) else max(map(len, str(shown or "").split("\n")))
            widths[i] = max(widths[i], wide)
        page.set_column(i, i, min(max(widths[i] + 1, 9), 55))
    if not formulas:
        return ""
    told = [headings]
    for r in [*range(1, len(rows) + 1)][:MOST_TOLD] + ([last] if totals else []):
        told.append(["Total" if r == last and i == 0 else _tell(answers.get((r, i), cells.get((r, i))), kinds[i], (r, i) in formulas) for i in range(len(columns))])
    return f"{name}:\n" + "\n".join(" | ".join(row) for row in told)


def _tell(value, kind: str, formula: bool) -> str:
    if value is None:
        return "(Excel works it out)" if formula else ""
    if isinstance(value, datetime):
        return f"{value:%Y-%m-%d}"
    if isinstance(value, (int, float)):
        return f"{value * 100:.6g}%" if kind == "percent" else f"{round(value, 4):,}"
    return value[:60]


def _place(formula: str, headings: list[str], row: int, last: int, where: str) -> str:
    """[Heading] becomes the cell of that column in this row, or the whole column when it is all of a SUM and the like.
    A model gets headings right and column letters wrong."""
    letters = {h.casefold(): xl_col_to_name(i) for i, h in reversed([*enumerate(headings)])}

    def letter(heading: str) -> str:
        found = letters.get(" ".join(heading.split()).casefold())
        if found is None:
            raise MakeError(f"{where}: there is no column [{heading}]. The columns are {', '.join(f'[{h}]' for h in headings)}.")
        return found

    formula = _WHOLE.sub(lambda m: f"{m[1]}({letter(m[2])}$2:{letter(m[2])}${last})", formula)
    return _HEADING.sub(lambda m: f"{letter(m[1])}{row}", formula)


def _answers(formulas: dict[tuple[int, int], str], cells: Cells, name: str) -> dict[tuple[int, int], float]:
    """Work out what we can. A formula may use another one, so go round until nothing new comes."""
    answers: dict[tuple[int, int], float] = {}
    left = dict(formulas)
    for _ in range(10):
        # A formula that uses one we don't know yet must wait, not count it as empty.
        known = cells | {at: "?" for at in left} | answers
        found = {}
        for at, formula in left.items():
            try:
                found[at] = _work_out(formula, known)
            except _TooHard:
                continue
            except ZeroDivisionError:
                raise MakeError(f"“{name}”, cell {xl_col_to_name(at[1])}{at[0] + 1}: {formula} divides by zero or by an empty cell.") from None
        if not found:
            break
        answers |= found
        left = {k: v for k, v in left.items() if k not in found}
    return answers
