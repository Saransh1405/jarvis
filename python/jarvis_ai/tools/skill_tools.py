"""Let a bot follow, save and pause its own skills from chat."""

import re
from typing import Any

from jarvis_ai.billing.plans import PlanLimitError
from jarvis_ai.policy.policy import Tier
from jarvis_ai.tools.base import NotPossible, Tool
from jarvis_ai.tools.context import ToolContext
from jarvis_ai.tools.read_files import read_skill_files

_DAYS = ("mon", "tue", "wed", "thu", "fri", "sat", "sun")
_NO_SKILLS = "Error: skills are not set up."
FILES_COME = (
    "These files come with the skill. Use them as its instructions say: follow a template’s wording and order, and take facts such as prices only from "
    "them. Before you use a price, discount or rule from them, check its condition, such as a smallest amount, for each item. You can also name them in tools that take a file."
)


def _text(args: dict[str, Any], key: str, limit: int) -> str:
    return str(args.get(key) or "").strip()[:limit]


async def _use(args: dict[str, Any], ctx: ToolContext) -> str:
    if ctx.skills is None or not ctx.user_id:
        return _NO_SKILLS
    skill = await ctx.skills.find_usable(ctx.user_id, ctx.bot_scope, _text(args, "name", 80))
    if skill is None:
        return "Error: there is no skill with that name."
    steps = "".join(f"\n{i}. {s}" for i, s in enumerate(skill.steps, start=1))
    text = f"Follow these instructions from the user now:\n{skill.instructions}" + (f"\n\nSteps:{steps}" if steps else "")
    if skill.files:
        question = f"{ctx.said or ctx.task_text}\n{skill.instructions}".strip()[:2000]
        llm = await ctx.llm() if ctx.llm is not None else None
        text += f"\n\n{FILES_COME}\n\n{await read_skill_files(ctx.files, ctx.user_id, skill.files, question, llm)}"
    return text


async def _pick_files(args: dict[str, Any], ctx: ToolContext) -> list[dict[str, Any]]:
    """The files to keep with the skill. Raises LookupError, worded for the model."""
    asked = args.get("files") or []
    asked = asked if isinstance(asked, list) else [asked]
    names = [n for f in asked if (n := str(f.get("name") if isinstance(f, dict) else f).strip())]
    if not names:
        return []
    if ctx.files is None:
        raise LookupError("files aren’t set up here.")
    rows = await ctx.files.to_send(ctx.user_id, ctx.bot_scope, names, conversation_id=ctx.conversation_id, task_id=ctx.task_id)
    return [{"id": r.id, "name": r.name} for r in rows]


async def _save(args: dict[str, Any], ctx: ToolContext) -> str:
    from jarvis_ai.skills.service import SkillError

    if ctx.skills is None or not ctx.user_id:
        return _NO_SKILLS
    name = " ".join(_text(args, "name", 80).split())
    instructions = _text(args, "instructions", 4000)
    if not name or not instructions:
        return "Error: a skill needs a name and instructions."
    raw, at_time = args.get("days") or [], _text(args, "time", 5)
    days = [_DAYS.index(str(d).lower()[:3]) for d in raw if str(d).lower()[:3] in _DAYS] if isinstance(raw, list) else []
    if bool(raw) != bool(at_time) or len(days) != len(raw):
        return "Error: a routine needs both days (mon to sun) and a time (HH:MM)."
    if at_time and not re.fullmatch(r"([01]\d|2[0-3]):[0-5]\d", at_time):
        return "Error: time must be HH:MM on a 24-hour clock."
    files = args.get("files") or []
    try:
        if not (isinstance(files, list) and all(isinstance(f, dict) and f.get("id") for f in files)):  # a planned step comes without prepare
            files = await _pick_files(args, ctx)
        skill = await ctx.skills.create(
            ctx.user_id, ctx.bot_scope, name=name, instructions=instructions, days=days or None, at_time=at_time or None,
            skip=[str(d) for d in args.get("skip_dates") or []] if isinstance(args.get("skip_dates"), list) else [],
            shared=args.get("for_all_bots") is True, files=[f["id"] for f in files],
        )
    except (SkillError, PlanLimitError, LookupError) as exc:
        return f"Error: {exc}"
    return (
        f"Saved the skill “{skill.name}”" + (f" with {', '.join(f'“{f['name']}”' for f in skill.files)}" if skill.files else "")
        + (f". It runs {skill.when()}." if skill.is_routine else ".") + (" Every bot can use it." if skill.shared else "")
    )


async def _propose_save(args: dict[str, Any], ctx: ToolContext) -> dict[str, Any]:
    if ctx.bot_chat is not None and ctx.user_id and not ctx.bot_scope:
        await ctx.bot_chat.not_about_a_bot(ctx.user_id, ctx.said)
    # The user is shown the very files that will be kept, and only asked about sharing when it is on.
    rest = {k: v for k, v in args.items() if k not in ("files", "for_all_bots")}
    if args.get("for_all_bots") is True:
        rest["for_all_bots"] = True
    try:
        files = await _pick_files(args, ctx)
    except LookupError as exc:
        raise NotPossible(f"Error: {exc}") from None
    return {**rest, "files": files} if files else rest


async def _pause(args: dict[str, Any], ctx: ToolContext) -> str:
    if ctx.skills is None or not ctx.user_id:
        return _NO_SKILLS
    skill = await ctx.skills.find(ctx.user_id, ctx.bot_scope, _text(args, "name", 80))
    if skill is None or not skill.is_routine:
        return "Error: there is no routine with that name."
    await ctx.skills.update(ctx.user_id, skill.id, paused=True)
    return f"Paused “{skill.name}”. It can be turned back on in Skills."


def skill_tools() -> list[Tool]:
    name = {"type": "string", "description": "The skill's exact name."}
    return [
        Tool(
            name="use_skill",
            description="Get the user's saved instructions for one of your skills, then follow them.",
            tier=Tier.SAFE,
            parameters={"type": "object", "properties": {"name": name}, "required": ["name"]},
            async_run=_use,
        ),
        Tool(
            name="save_skill",
            description=(
                "Save instructions as a skill, only when the user asks for one or wants something done on a schedule "
                "(for example 'every weekday at 8 check my inbox'). With days and time it becomes a routine that runs "
                "by itself in the user's time zone. Never for reminding the user of something, even every day: that is "
                "set_reminder. A routine is for work you do, such as searching or summarising. It can't start when an email "
                "arrives, a web page changes, something happens on GitHub or in Linear or Notion, or another app calls: for that, use create_bot in the main chat, or change_bot for yourself."
            ),
            tier=Tier.ALWAYS_CONFIRM,
            parameters={
                "type": "object",
                "properties": {
                    "name": {"type": "string", "description": "Short name, at most 6 words."},
                    "instructions": {
                        "type": "string",
                        "description": "What to do each time, complete enough to follow without this chat.",
                    },
                    "days": {"type": "array", "items": {"type": "string", "enum": list(_DAYS)}},
                    "time": {"type": "string", "description": "HH:MM, 24-hour, the user's local time."},
                    "skip_dates": {"type": "array", "items": {"type": "string"}, "description": "Days it should not run, YYYY-MM-DD, only if the user named them."},
                    "files": {"type": "array", "items": {"type": "string"}, "description": (
                        "Full names of files that belong to it and are needed each time, such as a template or a price list the user attached. Only if the user wants them in it."
                    )},
                    "for_all_bots": {"type": "boolean", "description": "true lets every bot of the user use it, only if they ask for that."},
                },
                "required": ["name", "instructions"],
            },
            prepare=_propose_save,
            async_run=_save,
        ),
        Tool(
            name="pause_routine",
            description="Stop one of your own routines from running until the user turns it back on. Never for another bot.",
            tier=Tier.SAFE,
            parameters={"type": "object", "properties": {"name": name}, "required": ["name"]},
            async_run=_pause,
        ),
    ]
