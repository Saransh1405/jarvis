"""What a report is made of. The model gives data, never HTML, and only what is checked here is kept and shown."""

import json
import math
import re
from typing import Any

MOST_BLOCKS = 40
MOST_BUTTONS = 6
MOST_NUMBERS = 8
MOST_SERIES = 6
MOST_POINTS = 400
MOST_COLUMNS = 12
MOST_ROWS = 300
MOST_TEXT = 8000
MOST_BYTES = 300_000
CHARTS = ("line", "bar")
TYPES = ("heading", "text", "numbers", "chart", "table", "button")
_SIGNS = re.compile(r"[₹$€£¥%,\s]")


class ReportError(Exception):
    """Worded for the model."""


def _line(value: Any, limit: int = 120) -> str:
    return " ".join(str("" if value is None else value).split())[:limit]


def _list(block: dict[str, Any], key: str, where: str) -> list:
    found = block.get(key)
    if not isinstance(found, list) or not found:
        raise ReportError(f"{where} needs “{key}”, a list that isn’t empty.")
    return found


def number(value: Any) -> float | int | None:
    """None = not known. Raises ReportError."""
    if value is None or isinstance(value, str) and value.strip().lower() in ("", "-", "–", "—", "n/a", "null", "none"):
        return None
    try:
        if isinstance(value, bool):
            raise ValueError
        found = float(_SIGNS.sub("", value) if isinstance(value, str) else value)
    except (TypeError, ValueError):
        raise ReportError(f"“{_line(value, 40)}” is not a plain number. Write it in full, such as 1250000 for 12.5 lakh.") from None
    if not math.isfinite(found):
        raise ReportError("a chart can’t show endless numbers.")
    return int(found) if found == int(found) and abs(found) < 1e15 else found


def _title(block: dict[str, Any], kind: str) -> str:
    if not (title := _line(block.get("title"))):
        raise ReportError(f"each {kind} needs a title.")
    return title


def _heading(block: dict[str, Any]) -> dict[str, Any]:
    if not (text := _line(block.get("text") or block.get("title"))):
        raise ReportError("a heading needs its text.")
    return {"text": text}


def _text(block: dict[str, Any]) -> dict[str, Any]:
    text = str(block.get("text") or "").strip()
    if not text:
        raise ReportError("a text block needs its text.")
    if len(text) > MOST_TEXT:
        raise ReportError(f"a text block can have up to {MOST_TEXT} characters.")
    return {"text": text}


def _numbers(block: dict[str, Any]) -> dict[str, Any]:
    items = []
    for item in _list(block, "items", "a numbers block")[:MOST_NUMBERS]:
        if not isinstance(item, dict) or not (label := _line(item.get("label"), 60)) or not (value := _line(item.get("value"), 40)):
            raise ReportError("each of the items needs a label and a value.")
        items.append({"label": label, "value": value, "note": _line(item.get("note"), 80)})
    return {"items": items}


def _chart(block: dict[str, Any]) -> dict[str, Any]:
    title = _title(block, "chart")
    kind = str(block.get("chart") or "bar").lower()
    if kind not in CHARTS:
        raise ReportError(f"a chart is one of: {', '.join(CHARTS)}.")
    labels = [_line(x, 40) for x in _list(block, "labels", f"the chart “{title}”")]
    series, names = [], set()
    for one in _list(block, "series", f"the chart “{title}”"):
        if not isinstance(one, dict) or not isinstance(one.get("values"), list):
            raise ReportError(f"each of the series in “{title}” needs a name and values.")
        values = [number(v) for v in one["values"]]
        name = _line(one.get("name"), 40) or title
        if len(values) != len(labels):
            raise ReportError(f"“{name}” in “{title}” has {len(values)} values for {len(labels)} labels. Give one for each, null when it isn’t known.")
        if name.casefold() in names:
            raise ReportError(f"two of the series in “{title}” are called “{name}”.")
        names.add(name.casefold())
        series.append({"name": name, "values": values})
    if len(series) > MOST_SERIES:
        raise ReportError(f"a chart can have up to {MOST_SERIES} series. Use a table, or more than one chart.")
    if not any(v is not None for s in series for v in s["values"]):
        raise ReportError(f"the chart “{title}” has no numbers. Leave it out until there are some.")
    return {"title": title, "chart": kind, "unit": _line(block.get("unit"), 12), "labels": labels[-MOST_POINTS:],
            "series": [{**s, "values": s["values"][-MOST_POINTS:]} for s in series]}


def _table(block: dict[str, Any]) -> dict[str, Any]:
    title = _title(block, "table")
    columns = [_line(c, 60) for c in _list(block, "columns", f"the table “{title}”")]
    if len(columns) > MOST_COLUMNS:
        raise ReportError(f"a table can have up to {MOST_COLUMNS} columns.")
    rows = block.get("rows") or []
    if not isinstance(rows, list) or any(not isinstance(r, list) or len(r) > len(columns) for r in rows):
        raise ReportError(f"each row of “{title}” is a list with one cell for each of the {len(columns)} columns.")
    if len(rows) > MOST_ROWS:
        raise ReportError(f"a table can have up to {MOST_ROWS} rows. Keep the ones that matter most.")
    return {"title": title, "columns": columns, "rows": [[_line(c, 500) for c in r] + [""] * (len(columns) - len(r)) for r in rows]}


def _button(block: dict[str, Any]) -> dict[str, Any]:
    if not (label := _line(block.get("label"), 40)) or not (skill := _line(block.get("skill"), 80)):
        raise ReportError("a button needs a label and the name of one of your skills.")
    return {"label": label, "skill": skill}


_CHECKS = {"heading": _heading, "text": _text, "numbers": _numbers, "chart": _chart, "table": _table, "button": _button}


def titled(blocks: list[dict[str, Any]], title: str) -> dict[str, Any] | None:
    """The chart or table with this title."""
    wanted = _line(title).casefold()
    return next((b for b in blocks if b.get("title", "").casefold() == wanted), None)


def check(raw: Any, old: list[dict[str, Any]] | None = None) -> list[dict[str, Any]]:
    """The blocks to keep. One with keep=true stays as it is in old. Raises ReportError."""
    if isinstance(raw, str):  # small models send the list as text
        try:
            raw = json.loads(raw)
        except ValueError:
            raise ReportError("“blocks” must be a list of blocks.") from None
    if not isinstance(raw, list) or not raw:
        raise ReportError("a report needs at least one block.")
    if len(raw) > MOST_BLOCKS:
        raise ReportError(f"a report can have up to {MOST_BLOCKS} blocks.")
    blocks: list[dict[str, Any]] = []
    for block in raw:
        if not isinstance(block, dict):
            raise ReportError("each block is an object with a type.")
        if block.get("keep") is True:
            title = _title(block, "block to keep")
            if (kept := titled(old or [], title)) is None:
                raise ReportError(f"the report has no chart or table called “{title}” to keep. Give its data.")
            new = kept
        elif (kind := block.get("type")) in _CHECKS:
            new = {"type": kind, **_CHECKS[kind](block)}
        else:
            raise ReportError(f"“{_line(kind, 30)}” isn’t a type of block. Use one of: {', '.join(TYPES)}.")
        if "title" in new and titled(blocks, new["title"]):
            raise ReportError(f"two blocks are called “{new['title']}”. Give each chart and table its own title.")
        blocks.append(new)
    if sum(b["type"] == "button" for b in blocks) > MOST_BUTTONS:
        raise ReportError(f"a report can have up to {MOST_BUTTONS} buttons.")
    return _fits(blocks)


def _fits(blocks: list[dict[str, Any]]) -> list[dict[str, Any]]:
    if len(json.dumps(blocks, ensure_ascii=False).encode()) > MOST_BYTES:
        raise ReportError("that is too much for one report. Shorten the tables or split it in two.")
    return blocks


def add(blocks: list[dict[str, Any]], title: str, row: Any) -> list[dict[str, Any]]:
    """With one more row in a table, or one more point in a chart. The oldest make room. Raises ReportError."""
    block = titled(blocks, title)
    if block is None:
        names = ", ".join(f"“{b['title']}”" for b in blocks if "title" in b) or "none"
        raise ReportError(f"the report has no chart or table called “{_line(title)}”. It has: {names}.")
    if not isinstance(row, list) or not row:
        raise ReportError("“row” is a list of cells.")
    if block["type"] == "table":
        if len(row) > len(block["columns"]):
            raise ReportError(f"a row of “{block['title']}” has these cells: {', '.join(block['columns'])}.")
        cells = [_line(c, 500) for c in row] + [""] * (len(block["columns"]) - len(row))
        if cells in block["rows"]:
            return blocks  # a run that is tried again adds nothing twice
        new = {**block, "rows": [*block["rows"], cells][-MOST_ROWS:]}
    else:
        series = block["series"]
        if len(row) != len(series) + 1 or not (label := _line(row[0], 40)):
            raise ReportError(f"for “{block['title']}” give its label, then a number for each of: {', '.join(s['name'] for s in series)}.")
        values = [number(v) for v in row[1:]]
        labels = block["labels"]
        at = labels.index(label) if label in labels else len(labels)  # the same day again takes the place of the first
        new = {
            **block, "labels": [*labels[:at], label, *labels[at + 1:]][-MOST_POINTS:],
            "series": [{**s, "values": [*s["values"][:at], v, *s["values"][at + 1:]][-MOST_POINTS:]} for s, v in zip(series, values, strict=True)],
        }
    return _fits([new if b is block else b for b in blocks])
