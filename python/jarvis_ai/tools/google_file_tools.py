"""Read and change the Google files the user picked, see google/drive.py.

Every change asks the user first. Only adding rows to a sheet can be allowed to run by itself, and then Google itself may
still want a yes, for a sheet other people share.
"""

import csv
import io
import json
import re
import uuid
from collections.abc import Awaitable, Callable
from functools import wraps
from typing import Any

from jarvis_ai.files import office
from jarvis_ai.google import drive as gdrive
from jarvis_ai.google.mcp import NeedsYes
from jarvis_ai.google.service import GoogleError
from jarvis_ai.policy.policy import Tier
from jarvis_ai.tools.base import NotPossible, Tool
from jarvis_ai.tools.context import ToolContext
from jarvis_ai.tools.outside import outside_text

READ_LIMIT = 12_000
MOST_TABS = 10
MOST_ROWS, MOST_CELLS = 200, 50  # of one change
MOST_TEXT = 20_000
# What a sheet would run instead of show. A page or email could otherwise get a bot to write one that sends data away.
_FORMULA = re.compile(r"^\s*(=|[+@-]\s*[A-Za-z(=])")
NEW = {"doc": gdrive.DOC, "sheet": gdrive.SHEET, "slides": gdrive.SLIDES}

Handler = Callable[[dict[str, Any], ToolContext], Awaitable[str]]


def _files_tool(handler: Handler) -> Handler:
    @wraps(handler)
    async def run(args: dict[str, Any], ctx: ToolContext) -> str:
        if not ctx.user_id or ctx.drive is None:
            return "Error: Google files aren’t set up here."
        try:
            return await handler(args, ctx)
        except NeedsYes as exc:
            return f"Error: {exc} Other people share this file. Call again with ask_first set to true, so that the user is asked."
        except GoogleError as exc:
            return f"Error: {exc}"

    return run


def _text(args: dict[str, Any], key: str) -> str:
    return str(args.get(key) or "").strip()


async def _file(args: dict[str, Any], ctx: ToolContext, mime: str = "") -> gdrive.PickedFile:
    file = await ctx.drive.find(ctx.user_id, ctx.bot_scope, _text(args, "name"))
    if mime and file.mime != mime:
        raise GoogleError(f"“{file.name}” is not a {gdrive.kind_name(mime)}.")
    return file


def _rows(text: str) -> list[list[str]]:
    """One row a line, cells divided by |."""
    rows = [[cell.strip() for cell in line.split("|")] for line in text.strip().splitlines() if line.strip()]
    if not rows:
        raise GoogleError("Give at least one row: one line each, with | between the cells.")
    if len(rows) > MOST_ROWS or max(map(len, rows)) > MOST_CELLS:
        raise GoogleError(f"Give at most {MOST_ROWS} rows of {MOST_CELLS} cells at a time.")
    if bad := next((c for r in rows for c in r if _FORMULA.match(c)), None):
        raise GoogleError(f"Formulas can’t be written, and “{bad[:40]}” would be one. Write the value itself.")
    return rows


def _tab(name: str) -> str:
    return "'" + name.replace("'", "''") + "'"


def _column(index: int) -> str:
    letters = ""
    while index >= 0:
        index, rest = divmod(index, 26)
        letters, index = chr(ord("A") + rest) + letters, index - 1
    return letters


async def _tabs(ctx: ToolContext, file_id: str) -> list[str]:
    got = await ctx.drive.call(ctx.user_id, "sheets", "get_spreadsheet", {"spreadsheetId": file_id, "fields": ["sheets.properties.title"]})
    book = got.get("content") if isinstance(got.get("content"), dict) else got
    return [t for s in book.get("sheets") or [] if (t := (s.get("properties") or {}).get("title"))]


def _fit(lines: list[str], question: str, room: int) -> tuple[list[str], bool]:
    """All of them, or the first ones and those that share words with the question."""
    if sum(len(line) + 1 for line in lines) <= room:
        return lines, False
    words = {w for w in re.findall(r"\w{3,}", question.casefold())}
    keep = set(range(min(20, len(lines))))
    keep |= set(sorted(range(len(lines)), key=lambda i: -sum(w in lines[i].casefold() for w in words))[:200])
    out, size = [], 0
    for i in sorted(keep):
        if size + len(lines[i]) > room:
            break
        out.append(lines[i])
        size += len(lines[i]) + 1
    return out or [lines[0][:room]], True


async def _sheet_text(ctx: ToolContext, file_id: str, question: str) -> tuple[str, bool]:
    """Every tab with its row numbers and column letters, and the sums of its columns, which models get wrong."""
    tabs = await _tabs(ctx, file_id)
    said, cut = [], len(tabs) > MOST_TABS
    for tab in tabs[:MOST_TABS]:
        got = await ctx.drive.call(ctx.user_id, "sheets", "get_values", {"spreadsheetId": file_id, "range": _tab(tab)})
        values = [["" if c is None else str(c) for c in row] for row in got.get("values") or []]
        if not values:
            said.append(f"Tab “{tab}”: empty.")
            continue
        as_csv = io.StringIO()
        csv.writer(as_csv).writerows(values)
        about = office.look_inside("csv", as_csv.getvalue().encode())["about"]
        width = max(map(len, values))
        lines = [f"row {n}: {' | '.join(row)}" for n, row in enumerate(values, 1)]
        shown, short = _fit(lines, question, READ_LIMIT // min(len(tabs), MOST_TABS))
        cut = cut or short
        said.append("\n".join([f"Tab “{tab}” (columns A to {_column(width - 1)}). {about}".strip(), *shown]))
    return "\n\n".join(said), cut


@_files_tool
async def _read(args: dict[str, Any], ctx: ToolContext) -> str:
    file = await _file(args, ctx)
    question = _text(args, "question")[:500]
    if file.mime == gdrive.SHEET:
        text, cut = await _sheet_text(ctx, file.file_id, question)
    else:
        got = await ctx.drive.call(ctx.user_id, "drive", "read_file_content", {"fileId": file.file_id})
        lines, cut = _fit(str(got.get("fileContent") or got.get("text") or "").splitlines(), question, READ_LIMIT)
        text = "\n".join(lines)
    note = " Only parts of this long file are shown: say so if the answer may be in the rest." if cut else ""
    return f"“{file.name}”, a {gdrive.kind_name(file.mime)}.{note}\n{outside_text(text or '(it is empty)')}"


@_files_tool
async def _add_rows(args: dict[str, Any], ctx: ToolContext) -> str:
    file = await _file(args, ctx, gdrive.SHEET)
    rows = _rows(_text(args, "rows"))
    tab = _text(args, "tab")
    if not tab:
        tab = (await _tabs(ctx, file.file_id) or ["Sheet1"])[0]
    await ctx.drive.call(
        ctx.user_id, "sheets", "append_values", {"spreadsheetId": file.file_id, "range": _tab(tab), "values": rows},
        writes=True, approved=ctx.approved,
    )
    return f"Added {len(rows)} row{'s' if len(rows) != 1 else ''} to the tab “{tab}” of “{file.name}”."


@_files_tool
async def _change_cells(args: dict[str, Any], ctx: ToolContext) -> str:
    file = await _file(args, ctx, gdrive.SHEET)
    where, rows = _text(args, "cells"), _rows(_text(args, "rows"))
    if not where:
        return "Error: say which cells, such as B4 or 'Jan'!A2:C5."
    await ctx.drive.call(
        ctx.user_id, "sheets", "update_values", {"spreadsheetId": file.file_id, "range": where, "values": rows},
        writes=True, approved=ctx.approved,
    )
    return f"Changed {where} in “{file.name}”."


@_files_tool
async def _edit(args: dict[str, Any], ctx: ToolContext) -> str:
    file = await _file(args, ctx)
    if file.mime not in (gdrive.DOC, gdrive.SLIDES):
        return "Error: only a Google Doc or Google Slides can be edited this way. For a sheet use change_sheet_cells."
    find, new, added = _text(args, "find"), str(args.get("replace_with") or "")[:MOST_TEXT], str(args.get("add_text") or "")[:MOST_TEXT]
    requests: list[dict[str, Any]] = []
    if find:
        requests.append({"replaceAllText": {"containsText": {"text": find, "matchCase": True}, "replaceText": new}})
    if added.strip():
        if file.mime != gdrive.DOC:
            return "Error: to add to slides, use add_slide."
        requests.append({"insertText": {"endOfSegmentLocation": {}, "text": "\n" + added.strip("\n")}})
    if not requests:
        return "Error: say what to replace (find and replace_with), or what to add at the end (add_text)."
    server, tool, key = ("docs", "update_doc", "documentId") if file.mime == gdrive.DOC else ("slides", "update_presentation", "presentationId")
    got = await ctx.drive.call(ctx.user_id, server, tool, {key: file.file_id, "requests": requests}, writes=True, approved=ctx.approved)
    done = []
    if find:
        replies = got.get("replies") or [{}]
        changed = (replies[0].get("replaceAllText") or {}).get("occurrencesChanged", 0)
        if not changed and not added.strip():
            return f"Error: “{find[:80]}” isn’t in “{file.name}”, so nothing was changed. Read the file and copy the words exactly."
        done.append(f"replaced “{find[:80]}” {changed} time{'s' if changed != 1 else ''}")
    if added.strip():
        done.append("added the text at the end")
    return f"In “{file.name}”: {' and '.join(done)}."


def _slide_requests(title: str, points: str) -> list[dict[str, Any]]:
    slide, head, body = (f"j_{uuid.uuid4().hex[:20]}" for _ in range(3))
    requests: list[dict[str, Any]] = [
        {"createSlide": {
            "objectId": slide,
            "slideLayoutReference": {"predefinedLayout": "TITLE_AND_BODY"},
            "placeholderIdMappings": [
                {"layoutPlaceholder": {"type": "TITLE", "index": 0}, "objectId": head},
                {"layoutPlaceholder": {"type": "BODY", "index": 0}, "objectId": body},
            ],
        }},
        {"insertText": {"objectId": head, "text": title}},
    ]
    if points:
        requests.append({"insertText": {"objectId": body, "text": points}})
    return requests


@_files_tool
async def _add_slide(args: dict[str, Any], ctx: ToolContext) -> str:
    file = await _file(args, ctx, gdrive.SLIDES)
    title, points = _text(args, "title")[:300], _text(args, "points")[:2000]
    if not title:
        return "Error: the slide needs a title."
    await ctx.drive.call(
        ctx.user_id, "slides", "update_presentation",
        {"presentationId": file.file_id, "requests": _slide_requests(title, points)}, writes=True, approved=ctx.approved,
    )
    return f"Added the slide “{title}” to the end of “{file.name}”."


@_files_tool
async def _create(args: dict[str, Any], ctx: ToolContext) -> str:
    kind, title, text = _text(args, "kind").lower(), _text(args, "title")[:200], str(args.get("text") or "")[:MOST_TEXT].strip()
    if kind not in NEW or not title:
        return "Error: give kind (doc, sheet or slides) and a title."
    body: dict[str, Any] = {"title": title, "contentMimeType": NEW[kind]}
    if text and kind == "doc":
        body.update(textContent=text, contentMimeType="text/plain")
    elif text and kind == "sheet":
        table = io.StringIO()
        csv.writer(table).writerows(_rows(text))
        body.update(textContent=table.getvalue(), contentMimeType="text/csv")
    made = await ctx.drive.call(ctx.user_id, "drive", "create_file", body, writes=True, approved=ctx.approved)
    if not made.get("id"):
        return "Error: Google didn’t say that the file was made. Check your Drive before trying again."
    file = await ctx.drive.keep(ctx.user_id, str(made["id"]), bot=ctx.bot_scope)
    extra = " It is empty: add slides with add_slide." if kind == "slides" else ""
    return f"Made “{file.name}” in the user’s Google Drive: {file.url}{extra}"


async def _check(args: dict[str, Any], ctx: ToolContext) -> dict[str, Any]:
    """Before the user is asked: the file must be one this bot may use, and is shown under its exact name."""
    if ctx.drive is None or not ctx.user_id:
        raise NotPossible("Error: Google files aren’t set up here.")
    try:
        file = await _file(args, ctx)
        if "rows" in args:
            _rows(_text(args, "rows"))
    except GoogleError as exc:
        raise NotPossible(f"Error: {exc}") from None
    return {**args, "name": file.name}


def _tool(name: str, description: str, tier: Tier, properties: dict[str, str], required: list[str], run: Handler, **more: Any) -> Tool:
    shapes = {k: {"type": "boolean" if k == "ask_first" else "string", "description": v} for k, v in properties.items()}
    return Tool(name=name, description=description, tier=tier, parameters={"type": "object", "properties": shapes, "required": required}, async_run=run, **more)


def google_file_tools() -> list[Tool]:
    name = "The file's exact name."
    rows = "One row per line, with | between the cells."
    return [
        _tool("read_google_file", "Read one of the Google files you may use. A sheet comes with row numbers and the sums of its columns.",
              Tier.SAFE, {"name": name, "question": "What you need from it. Long files show the parts that match this best."}, ["name", "question"], _read),
        _tool("add_sheet_rows", "Add rows at the bottom of a Google Sheet. Read the sheet first, and keep its columns.",
              Tier.CONFIRM_REQUIRED, {"name": name, "rows": rows, "tab": "Which tab. Leave out for the first one.",
                                      "ask_first": "Only after the tool said the user must be asked."}, ["name", "rows"], _add_rows,
              prepare=_check, always_ask=lambda args: bool(args.get("ask_first"))),
        _tool("change_sheet_cells", "Change cells that already have a place in a Google Sheet.", Tier.ALWAYS_CONFIRM,
              {"name": name, "cells": "Which cells, such as B4 or 'Jan'!A2:C5.", "rows": rows}, ["name", "cells", "rows"], _change_cells, prepare=_check),
        _tool("edit_google_file", "Replace words in a Google Doc or Google Slides, or add text at the end of a Doc.", Tier.ALWAYS_CONFIRM,
              {"name": name, "find": "Words to replace, exactly as the file has them.", "replace_with": "What takes their place.",
               "add_text": "Text to add at the end of a Doc."}, ["name"], _edit, prepare=_check),
        _tool("add_slide", "Add a slide with a title and points at the end of Google Slides.", Tier.ALWAYS_CONFIRM,
              {"name": name, "title": "The slide's title.", "points": "One point per line."}, ["name", "title"], _add_slide, prepare=_check),
        _tool("create_google_file", "Make a new Google Doc, Sheet or Slides in the user's Drive.", Tier.ALWAYS_CONFIRM,
              {"kind": "doc, sheet or slides", "title": "Its name.",
               "text": "What goes in it. A doc: plain text. A sheet: one row per line, with | between the cells. Slides start empty."},
              ["kind", "title"], _create),
    ]
