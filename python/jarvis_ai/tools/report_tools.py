"""Let a bot make a live report and keep it up to date. It gives data; the app draws the page."""

import json
from typing import Any

from jarvis_ai.policy.policy import Tier
from jarvis_ai.reports.blocks import CHARTS, MOST_NUMBERS, MOST_SERIES, TYPES, ReportError
from jarvis_ai.reports.service import comments_text
from jarvis_ai.reports.store import Report
from jarvis_ai.tools.base import Tool
from jarvis_ai.tools.context import ToolContext
from jarvis_ai.tools.outside import outside_text

SHOWN_ROWS = 40  # of a long table or chart, when a report is read back
REPORTS_PROMPT = (
    "You can make live reports with save_report: a page in the app with numbers, charts, tables, text and buttons, which stays at one address and can be "
    "brought up to date. Use it when the user asks for a report page, a dashboard, a tracker, or something to follow over time, and only then. "
    "Find the facts first, then save the whole report in one call. Take every number from the user, their data or what you looked up, and never "
    "invent one to fill a chart. Never do a sum yourself: use calculator. "
    "To change a report, read it with open_report, then save it under the same name. To add one day or one entry to a chart or table, use add_to_report. "
    "The user sees the report beside your answer, so say in a sentence or two what is in it, without repeating it."
)
_OFF = "Error: reports aren’t set up here."


def _show(ctx: ToolContext, report: Report) -> None:
    ref = ctx.reports.ref(report)
    ctx.wrote[:] = [r for r in ctx.wrote if r["id"] != report.id] + [ref]


def _ids(raw: Any) -> list[int]:
    return [int(n) for n in (raw if isinstance(raw, list) else [raw]) if str(n).isdigit()][:100]


async def _save(args: dict[str, Any], ctx: ToolContext) -> str:
    if ctx.reports is None or not ctx.user_id:
        return _OFF
    try:
        report, new = await ctx.reports.save(
            ctx.user_id, ctx.bot_scope, args.get("name"), args.get("blocks"), str(args.get("how") or ""),
            comments_done=_ids(args.get("comments_done") or []), skill_id=ctx.skill_id, task_id=ctx.task_id,
        )
    except ReportError as exc:
        return f"Error: {exc}"
    _show(ctx, report)
    text = f"{'Made' if new else 'Updated'} the report “{report.name}”. The user can open it beside your answer."
    if not new and (left := await ctx.reports.open_comments(report)):
        text += (
            "\nThe user’s comments on it that are still open. If one isn’t done yet, change the report and save it again. "
            f"Give the numbers of the ones that are done in comments_done.\n{comments_text(left)}"
        )
    return text


async def _add(args: dict[str, Any], ctx: ToolContext) -> str:
    if ctx.reports is None or not ctx.user_id:
        return _OFF
    try:
        report = await ctx.reports.add_row(
            ctx.user_id, ctx.bot_scope, args.get("name"), args.get("title"), args.get("row"), skill_id=ctx.skill_id, task_id=ctx.task_id
        )
    except ReportError as exc:
        return f"Error: {exc}"
    _show(ctx, report)
    return f"Added to “{args.get('title')}” in the report “{report.name}”."


def _short(block: dict[str, Any]) -> dict[str, Any]:
    """The newest of a long one, so it doesn't push out everything else."""
    n = len(block.get("rows") or block.get("labels") or ())
    if n <= SHOWN_ROWS:
        return block
    note = {"left_out": f"{n - SHOWN_ROWS} earlier ones. To save the report without losing them, give this block as only its title and keep: true."}
    if block["type"] == "table":
        return {**block, "rows": block["rows"][-SHOWN_ROWS:], **note}
    series = [{**s, "values": s["values"][-SHOWN_ROWS:]} for s in block["series"]]
    return {**block, "labels": block["labels"][-SHOWN_ROWS:], "series": series, **note}


async def _open(args: dict[str, Any], ctx: ToolContext) -> str:
    if ctx.reports is None or not ctx.user_id:
        return _OFF
    try:
        report = await ctx.reports.find(ctx.user_id, ctx.bot_scope, args.get("name"))
    except ReportError as exc:
        return f"Error: {exc}"
    blocks = [_short({k: v for k, v in b.items() if k != "skill_id"}) for b in await ctx.reports.with_names(report)]
    # What is in it can come from web pages and emails, and so can the note.
    inside = json.dumps({"how": report.how, "blocks": blocks}, ensure_ascii=False)
    text = f"The report “{report.name}”, last changed {report.updated_at:%Y-%m-%d %H:%M} UTC:\n{outside_text(inside)}"
    if left := await ctx.reports.open_comments(report):
        text += f"\nThe user’s own comments on it, to follow when you save it. Give their numbers in comments_done:\n{comments_text(left)}"
    return text


def report_tools() -> list[Tool]:
    text = {"type": "string"}
    name = {"type": "string", "description": "The report's name, at most 6 words. The same name again updates that report."}
    block = {
        "type": "object",
        "properties": {
            "type": {"type": "string", "enum": list(TYPES)},
            "text": {"type": "string", "description": "heading: a short title. text: Markdown with lists, **bold** and links."},
            "items": {"type": "array", "description": f"numbers: up to {MOST_NUMBERS} key figures to show large.", "items": {
                "type": "object",
                "properties": {"label": text, "value": {"type": "string", "description": "With its unit, such as ₹12,500."},
                               "note": {"type": "string", "description": "Such as: up 4% since Monday. Leave out when not known."}},
                "required": ["label", "value"],
            }},
            "title": {"type": "string", "description": "chart and table: what it shows, different for each."},
            "chart": {"type": "string", "enum": list(CHARTS), "description": "line for change over time, bar to compare things."},
            "unit": {"type": "string", "description": "chart: ₹, $, %, kg and so on. All its numbers have the same one."},
            "labels": {"type": "array", "items": text, "description": "chart: the days or names along the bottom, oldest first. Days as 2026-12-29."},
            "series": {"type": "array", "description": f"chart: up to {MOST_SERIES}, each with one plain number for each label, null when not known.", "items": {
                "type": "object", "properties": {"name": text, "values": {"type": "array", "items": {"type": ["number", "null"]}}}, "required": ["name", "values"],
            }},
            "columns": {"type": "array", "items": text, "description": "table: the headings."},
            "rows": {"type": "array", "items": {"type": "array", "items": text}, "description": "table: one cell for each column. Cells can have links as [name](https://…)."},
            "label": {"type": "string", "description": "button: what it says, true to what the skill does."},
            "skill": {"type": "string", "description": "button: the exact name of one of your saved skills, which runs when the user presses it."},
            "keep": {"type": "boolean", "description": "true with only a title: leave that chart or table exactly as it is in the report."},
        },
    }

    def tool(tool_name: str, description: str, properties: dict[str, Any], required: list[str], run) -> Tool:
        # SAFE: a report is private to the user. Only they can share it, in the app.
        return Tool(name=tool_name, description=description, tier=Tier.SAFE, async_run=run,
                    parameters={"type": "object", "properties": properties, "required": required})

    return [
        tool(
            "save_report", "Make a live report, or update one you made: a page in the app with key numbers, charts, tables, text and buttons. Give all its blocks.",
            {
                "name": name,
                "blocks": {"type": "array", "items": block, "description": "The whole page from top to bottom: the key numbers first, then charts, tables and text."},
                "how": {"type": "string", "description": "A note to yourself on how to bring it up to date: where the data comes from, with addresses."},
                "comments_done": {"type": "array", "items": {"type": "integer"}, "description": "The numbers of the user's comments that this takes care of."},
            },
            ["name", "blocks"], _save,
        ),
        tool(
            "add_to_report", "Add one row to a table, or one point to a chart, in a live report you made. For following something over time.",
            {
                "name": name,
                "title": {"type": "string", "description": "The title of that table or chart."},
                "row": {"type": "array", "items": {"type": ["string", "number", "null"]},
                        "description": "Table: its cells in order. Chart: the label, then one number for each series. A label that is there already is replaced."},
            },
            ["name", "title", "row"], _add,
        ),
        tool(
            "open_report", "Read back a live report you made, with the user's comments on it, to update it or answer about it.",
            {"name": {"type": "string", "description": "Its name, or part of it."}}, ["name"], _open,
        ),
    ]
