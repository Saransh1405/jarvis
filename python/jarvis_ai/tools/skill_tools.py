"""Let a bot follow, save and pause its own skills from chat."""

import re
from typing import Any

from jarvis_ai.billing.plans import PlanLimitError
from jarvis_ai.policy.policy import Tier
from jarvis_ai.tools.base import Tool
from jarvis_ai.tools.context import ToolContext

_DAYS = ("mon", "tue", "wed", "thu", "fri", "sat", "sun")
_NO_SKILLS = "Error: skills are not set up."


def _text(args: dict[str, Any], key: str, limit: int) -> str:
    return str(args.get(key) or "").strip()[:limit]


async def _use(args: dict[str, Any], ctx: ToolContext) -> str:
    if ctx.skills is None or not ctx.user_id:
        return _NO_SKILLS
    skill = await ctx.skills.find(ctx.user_id, ctx.bot_scope, _text(args, "name", 80))
    if skill is None:
        return "Error: there is no skill with that name."
    steps = "".join(f"\n{i}. {s}" for i, s in enumerate(skill.steps, start=1))
    return f"Follow these instructions from the user now:\n{skill.instructions}" + (f"\n\nSteps:{steps}" if steps else "")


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
    try:
        skill = await ctx.skills.create(
            ctx.user_id, ctx.bot_scope, name=name, instructions=instructions, days=days or None, at_time=at_time or None,
            skip=[str(d) for d in args.get("skip_dates") or []] if isinstance(args.get("skip_dates"), list) else [],
        )
    except (SkillError, PlanLimitError) as exc:
        return f"Error: {exc}"
    return f"Saved the skill “{skill.name}”" + (f". It runs {skill.when()}." if skill.is_routine else ".")


async def _propose_save(args: dict[str, Any], ctx: ToolContext) -> dict[str, Any]:
    if ctx.bot_chat is not None and ctx.user_id and not ctx.bot_scope:
        await ctx.bot_chat.not_about_a_bot(ctx.user_id, ctx.said)
    return args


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
