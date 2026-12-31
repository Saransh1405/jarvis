"""Make real files: Word, PDF, Excel and PowerPoint. The model gives the content, office/ writes the file."""

import asyncio
import json
import re
from typing import Any

from jarvis_ai.billing.plans import PlanLimitError
from jarvis_ai.files.office import money
from jarvis_ai.files.look import FileError
from jarvis_ai.files.storage import StorageError
from jarvis_ai.files.store import File
from jarvis_ai.images import SHAPES, ImageError
from jarvis_ai.images.service import MOST_PICTURES
from jarvis_ai.videos import SHAPES as VIDEO_SHAPES
from jarvis_ai.videos import VideoError
from jarvis_ai.videos.service import LONGEST, LONGEST_TO_CHANGE, SHORTEST, USUAL
from jarvis_ai.videos.service import MOST_PICTURES as MOST_VIDEO_PICTURES
from jarvis_ai.office import KINDS, MakeError, make
from jarvis_ai.policy.policy import Tier
from jarvis_ai.tools.base import Tool
from jarvis_ai.tools.context import ToolContext
from jarvis_ai.tools.outside import outside_text

FILES_PROMPT = (
    "You can make real files: create_document for Word and PDF, create_spreadsheet for Excel, create_presentation for PowerPoint. "
    "Use them when the user asks for a file, document, PDF, spreadsheet, Excel sheet, slides or presentation, and only then. "
    "Take every fact and number in a file from the user, their files or what you looked up, and never invent one to fill a gap. "
    "Never do a sum yourself, you get them wrong: in a spreadsheet give the column a formula, elsewhere use calculator. "
    "To change a file you made, make it again in full under the same name, which adds a version. If its content is not in this "
    "conversation, read it first with open_made_file. "
    "Files the user attached open by themselves. Use search_file to find more in a long Word, Excel, PowerPoint or CSV file, "
    "and add_up_sheet for any sum, count or average of a sheet, such as sales by city or by month: one call for each sum asked for. "
    "The user sees each file beside your answer, so say in a sentence or two what is in it, without a link and without repeating it all."
)
IMAGES_PROMPT = (
    "You can also make and change images with create_image, such as a poster, a logo, an illustration or an edited photo. Use it when the user asks "
    "for one, and make one at a time unless they ask for more, because each counts toward a monthly limit. "
    "To change an image, name it in start_from and say only what should change. For one you made, keep its name, which adds a version. "
    "You don’t see what you made, so don’t claim to have checked it: ask the user to check any words in it. "
    "Never make a sexual or degrading image of anyone, or one that shows a real person doing something they didn’t do."
)
RECORDINGS_PROMPT = (
    "The user can attach recordings and videos. You get what was said in them as text with times, so when you answer from one, say where in it, such as 12:40. "
    "For notes of a meeting, give what was decided and who does what by when, only as it was said. Use search_file to find more in a long one."
)
VIDEOS_PROMPT = (
    "You can also make and change short videos with create_video, up to 10 seconds, such as an ad, a product clip or a photo that comes to life. "
    "Use it only when the user asks for a video, and make one, because each costs a lot and few are allowed in a month. If the request leaves open "
    "what the video should show, ask first. It takes a few minutes: say that it will appear beside your answer and that they are told when it is ready. "
    "Never say it is ready or describe how it came out. "
    "Never make a sexual or degrading video of anyone, or one that shows a real person doing or saying something they didn’t."
)
_at_once = asyncio.Semaphore(2)  # a long one takes a processor for some seconds


def files_prompt(files) -> str:
    also = ((files.images, IMAGES_PROMPT), (files.videos, VIDEOS_PROMPT), (files.transcriber, RECORDINGS_PROMPT))
    return "\n".join([FILES_PROMPT, *(words for on, words in also if on is not None)])


def _name(args: dict[str, Any], kind: str) -> str:
    name = re.sub(r'[\\/:*?"<>|\x00-\x1f]', " ", str(args.get("name") or ""))
    name = " ".join(re.sub(r"\.(?:docx?|pdf|xlsx?|pptx?)$", "", name.strip(), flags=re.IGNORECASE).split())[:80].strip(" .")
    if not name:
        raise MakeError("Give the file a short name.")
    return f"{name}.{kind}"


async def _create(kind: str, args: dict[str, Any], ctx: ToolContext) -> str:
    if ctx.files is None or not ctx.user_id:
        return "Error: files aren’t set up here."
    content = {k: v for k, v in args.items() if k not in ("name", "format")}
    shown: list[str] = []
    try:
        name = _name(args, kind)
        async with _at_once:
            data = await asyncio.to_thread(make, kind, name.rpartition(".")[0], content, shown)
        file = await ctx.files.keep_made(
            ctx.user_id, name, KINDS[kind], data, content, bot_id=ctx.bot_scope, conversation_id=ctx.conversation_id, task_id=ctx.task_id
        )
    except (MakeError, PlanLimitError, FileError) as exc:
        return f"Error: {exc}"
    _show(ctx, file)
    again = f", version {file.version}. The earlier version is still in Files" if file.version > 1 else ""
    worked = "\nWhat the formulas gave, to check and to use from here on:\n" + "\n\n".join(shown) if shown else ""
    if kind == "pptx":
        again += f". It has {len(content['slides'])} slides in all"
    return f"Made “{file.name}”{again}. The user can open it beside your answer.{worked}"


def _show(ctx: ToolContext, file: File) -> None:
    ctx.made[:] = [f for f in ctx.made if f["name"] != file.name] + [file.ref]  # a second try takes the place of the first


async def _image(args: dict[str, Any], ctx: ToolContext) -> str:
    if ctx.files is None or ctx.files.images is None or not ctx.user_id:
        return "Error: making images isn’t set up here."
    start_from = args.get("start_from") or []
    if not isinstance(start_from, list):
        start_from = [start_from]
    try:
        file = await ctx.files.images.make(
            ctx.user_id, str(args.get("name") or ""), str(args.get("description") or ""), args.get("shape"), [str(n) for n in start_from],
            bot_id=ctx.bot_scope, conversation_id=ctx.conversation_id, task_id=ctx.task_id,
        )
    except (ImageError, LookupError, PlanLimitError, FileError) as exc:
        return f"Error: {exc}"
    _show(ctx, file)
    again = f", version {file.version}. The earlier version is still in Files" if file.version > 1 else ""
    return f"Made “{file.name}”{again}. The user sees it beside your answer."


async def _video(args: dict[str, Any], ctx: ToolContext) -> str:
    if ctx.files is None or ctx.files.videos is None or not ctx.user_id:
        return "Error: making videos isn’t set up here."
    start_from = args.get("start_from") or []
    if not isinstance(start_from, list):
        start_from = [start_from]
    videos = ctx.files.videos
    asked = (
        ctx.user_id, str(args.get("name") or ""), str(args.get("description") or ""), args.get("shape"), args.get("seconds"),
        [str(n) for n in start_from],
    )
    now = ctx.task_id is not None or ctx.jobs is None  # a background task has the time to wait for it
    try:
        if now:
            file = await videos.make(*asked, bot_id=ctx.bot_scope, conversation_id=ctx.conversation_id, task_id=ctx.task_id)
        else:
            file = await videos.start(ctx.jobs, *asked, bot_id=ctx.bot_scope, conversation_id=ctx.conversation_id)
    except (VideoError, LookupError, PlanLimitError, FileError) as exc:
        return f"Error: {exc}"
    _show(ctx, file)
    again = f", version {file.version}. The earlier version is still in Files" if file.version > 1 else ""
    if now:
        return f"Made “{file.name}”{again}. The user sees it beside your answer."
    return f"“{file.name}”{again} is being made now, which takes a few minutes. It appears beside your answer by itself, and the user is told when it is ready. Don’t make it again."


async def _document(args: dict[str, Any], ctx: ToolContext) -> str:
    return await _create(str(args.get("format") or "docx").lower().strip("."), args, ctx)


async def _spreadsheet(args: dict[str, Any], ctx: ToolContext) -> str:
    return await _create("xlsx", args, ctx)


async def _presentation(args: dict[str, Any], ctx: ToolContext) -> str:
    return await _create("pptx", args, ctx)


async def _open(args: dict[str, Any], ctx: ToolContext) -> str:
    if ctx.files is None or not ctx.user_id:
        return "Error: files aren’t set up here."
    made = await ctx.files.made_by(ctx.user_id, ctx.bot_scope)
    wanted = str(args.get("name") or "").strip().casefold()
    match = next((f for f in made if f.name.casefold() == wanted), None) or next(
        (f for f in made if wanted and wanted in f.name.casefold()), None
    )
    if match is None:
        names = ", ".join(f"“{n}”" for n in list(dict.fromkeys(f.name for f in made))[:20])
        made_so_far = f" You made: {names}." if names else ""
        return (
            f"Error: you made no file with that name.{made_so_far} This tool doesn’t see files the user attached. "
            "Those are open in the conversation: read them there, or with search_file."
        )
    content = await ctx.files.content(ctx.user_id, match.id)
    return f"“{match.name}”, version {match.version}, was made from:\n{outside_text(json.dumps(content, ensure_ascii=False))}"


async def _search(args: dict[str, Any], ctx: ToolContext) -> str:
    if ctx.files is None or not ctx.user_id:
        return "Error: files aren’t set up here."
    words = str(args.get("words") or "").strip()
    if not words:
        return "Error: say what to look for."
    try:
        found = await ctx.files.search(ctx.user_id, ctx.bot_scope, str(args.get("name") or ""), words[:500], ctx.conversation_id)
    except (LookupError, FileError, StorageError) as exc:
        return f"Error: {exc}"
    if not found:
        return "Nothing in that file matches. Try other words before you say it isn’t there."
    return f"The parts that match best. There may be more:\n{outside_text(found)}"


async def _add_up(args: dict[str, Any], ctx: ToolContext) -> str:
    if ctx.files is None or not ctx.user_id:
        return "Error: files aren’t set up here."
    ask = {k: str(args.get(k) or "").strip()[:200] for k in ("column", "by", "where", "equals")}
    if not any(ask.values()):
        return "Error: name a column by its heading."
    if ask["equals"] and not ask["where"]:
        return "Error: say in “where” which column must hold that."
    try:
        found = await ctx.files.add_up(ctx.user_id, ctx.bot_scope, str(args.get("name") or ""), ask, ctx.conversation_id)
    except (LookupError, FileError, StorageError) as exc:
        return f"Error: {exc}"
    if "error" in found:
        return f"Error: that didn’t work.\n{outside_text(found['error'])}"
    if not found["rows"]:
        return f"No row has “{ask['equals']}” in “{ask['where']}”. Check how the file writes it with search_file."
    signs = found["currency"]
    sign = "" if "," in signs else signs
    lines = []
    for name, rows, total in found["groups"]:
        shown = f"{rows:,} rows" if total is None else f"sum {money(sign, total, 12)}, {rows:,} rows, average {money(sign, total / rows, 6)}"
        lines.append(f"{name}: {shown}" if ask["by"] else shown)
    if ask["by"] and ask["column"] and not found["more"]:
        lines.append(f"All together: sum {money(sign, sum(g[2] for g in found['groups']), 12)}, {found['rows']:,} rows")
    if found["more"]:
        lines.append(f"({found['more']} smaller groups are left out.)")
    if "," in signs:
        lines.append(f"This column mixes {signs}, so these sums mean nothing. Tell the user.")
    elif ask["column"] and not signs:
        lines.append("The cells show no currency, so name one only if the heading or the user does.")
    return f"Worked out by code from every row, without total rows:\n{outside_text(chr(10).join([found['sheet'], *lines]))}"


_NAME = {"type": "string", "description": "Short file name for the user, without an ending. The same name again makes a new version."}


def _tool(name: str, description: str, properties: dict[str, Any], required: list[str], run) -> Tool:
    # SAFE: it only adds a private file, and never replaces one.
    return Tool(name=name, description=description, tier=Tier.SAFE, async_run=run,
                parameters={"type": "object", "properties": properties, "required": required})


def _image_tool() -> Tool:
    return _tool(
        "create_image", "Make an image from a description, or change images the user attached or you made, and give it to the user.",
        {
            "name": _NAME,
            "description": {"type": "string", "description": (
                "What the image shows, in full sentences: subject, setting, style, colours and light. Put words that must appear in it in quotes, exactly as "
                "they should read, and take facts such as a date or a price only from the user. When changing an image: what to change and what to keep."
            )},
            "shape": {"type": "string", "enum": list(SHAPES), "description": (
                "A poster is portrait, a slide or banner wide, a phone story tall. Leave out for square, or to keep the shape of the image you change."
            )},
            "start_from": {"type": "array", "items": {"type": "string"}, "description": f"Full file names of up to {MOST_PICTURES} images to change or combine. Leave out for a new one."},
        },
        ["name", "description"], _image,
    )


def _video_tool() -> Tool:
    return _tool(
        "create_video", "Make a short video with sound from a description or from images, or change a short video, and give it to the user. Takes a few minutes.",
        {
            "name": _NAME,
            "description": {"type": "string", "description": (
                "What happens in the video, in full sentences: subject, setting, action, camera, style, light and sound. Put words that are spoken or shown "
                "in quotes, and take facts such as a date or a price only from the user. When changing a video: only what to change, then “Keep everything else the same.”"
            )},
            "shape": {"type": "string", "enum": list(VIDEO_SHAPES), "description": "wide for a screen or YouTube, tall for a phone, such as Reels and Stories. Leave out for wide."},
            "seconds": {"type": "integer", "minimum": SHORTEST, "maximum": LONGEST, "description": f"Its length, {SHORTEST} to {LONGEST}. Leave out for {USUAL}."},
            "start_from": {"type": "array", "items": {"type": "string"}, "description": (
                f"Full file names of up to {MOST_VIDEO_PICTURES} images to bring to life or show in it, or of one video of up to {LONGEST_TO_CHANGE} seconds to change. Leave out for a new one."
            )},
        },
        ["name", "description"], _video,
    )


def file_tools(*, images: bool = False, videos: bool = False) -> list[Tool]:
    text = {"type": "string"}
    return [
        *([_image_tool()] if images else []),
        *([_video_tool()] if videos else []),
        _tool(
            "create_document", "Make a Word or PDF file and give it to the user.",
            {
                "name": _NAME,
                "format": {"type": "string", "enum": ["docx", "pdf"], "description": "docx = Word, which the user can edit. pdf = to print or send."},
                "markdown": {"type": "string", "description": "The whole text, ready to use, in Markdown. Start with '# ' and the title. Headings, lists, tables, **bold** and links work."},
            },
            ["name", "format", "markdown"], _document,
        ),
        _tool(
            "create_spreadsheet", "Make an Excel file and give it to the user.",
            {
                "name": _NAME,
                "sheets": {"type": "array", "items": {
                    "type": "object",
                    "properties": {
                        "name": text,
                        "columns": {"type": "array", "items": {
                            "type": "object",
                            "properties": {
                                "heading": text,
                                "type": {"type": "string", "enum": ["text", "number", "money", "percent", "date"],
                                         "description": "What the cells hold. Phone, account and ID numbers are text."},
                                "currency": {"type": "string", "description": "For money: its sign, such as ₹ or $."},
                                "formula": {"type": "string", "description": (
                                    "Needed for a column that follows from others, such as an amount or a share. Name columns by heading: "
                                    "=[Quantity]*[Rate], =[Amount]*(1+[GST]), =[Amount]/SUM([Amount]). It fills every row, so leave those cells empty."
                                )},
                                "total": {"type": "boolean", "description": "true adds the column up in a last row. Never write a total row yourself."},
                            },
                            "required": ["heading", "type"],
                        }},
                        "rows": {"type": "array", "items": {"type": "array", "items": text}, "description": (
                            "Each row has one cell for each column, as text: 1250.50, a percent with its sign such as 18%, dates as 2026-12-29, empty when not known. "
                            "Copy values as they were given. Leave cells empty under a column with a formula."
                        )},
                    },
                    "required": ["name", "columns", "rows"],
                }},
            },
            ["name", "sheets"], _spreadsheet,
        ),
        _tool(
            "create_presentation", "Make a PowerPoint file and give it to the user.",
            {
                "name": _NAME,
                "slides": {"type": "array", "description": (
                    "Every slide in order, the title slide included, so for 4 slides give 4. The first has only a title and a subtitle, and the rest have points or a table."
                ), "items": {
                    "type": "object",
                    "properties": {
                        "title": {"type": "string", "description": "What this slide says, in one line. On the first: the name of the presentation."},
                        "subtitle": {"type": "string", "description": "Only on the first slide."},
                        "points": {"type": "array", "items": text, "description": "3 to 6 short points."},
                        "table": {"type": "array", "items": {"type": "array", "items": text}, "description": "Instead of points: rows of cells, the headings first."},
                        "notes": {"type": "string", "description": "What to say while showing it."},
                    },
                    "required": ["title"],
                }},
            },
            ["name", "slides"], _presentation,
        ),
        _tool(
            "open_made_file", "Read back the content of a file you made earlier, to change it or answer about it. Not for files the user attached.",
            {"name": {"type": "string", "description": "Its name, or part of it."}}, ["name"], _open,
        ),
        _tool(
            "search_file", "Look for something in a Word, Excel, PowerPoint or CSV file the user attached or you made, or in what was said in a recording they attached.",
            {
                "name": {"type": "string", "description": "Its name, or part of it."},
                "words": {"type": "string", "description": "What to look for, in the words the file is likely to use."},
            },
            ["name", "words"], _search,
        ),
        _tool(
            "add_up_sheet", "Get right sums, counts and averages from all rows of an Excel or CSV file, for the whole sheet or for each group.",
            {
                "name": {"type": "string", "description": "The file's name, or part of it."},
                "column": {"type": "string", "description": "Heading of the column to add up. Leave out to only count rows."},
                "by": {"type": "string", "description": "Heading of the column to group by, such as City. Many dates are grouped by month."},
                "where": {"type": "string", "description": "Only rows where the column with this heading holds the value in equals."},
                "equals": {"type": "string", "description": "That value, written as in the file."},
            },
            ["name"], _add_up,
        ),
    ]
