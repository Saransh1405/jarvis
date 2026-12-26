"""Make and change bots from a chat. The user approves a card made by builder/chat.py, never the model's own words."""

from typing import Any

from jarvis_ai.policy.policy import Tier
from jarvis_ai.tools.base import NotPossible, Tool
from jarvis_ai.tools.context import ToolContext

_NOT_HERE = "Bots can only be made or changed in a chat with the user."


def _text(args: dict[str, Any], key: str, limit: int) -> str:
    return str(args.get(key) or "").strip()[:limit]


def _ready(ctx: ToolContext) -> None:
    if ctx.bot_chat is None or ctx.llm is None or not ctx.user_id:
        raise NotPossible(_NOT_HERE)


async def _propose_new(args: dict[str, Any], ctx: ToolContext) -> dict[str, Any]:
    _ready(ctx)
    if ctx.bot_scope:
        raise NotPossible("Only Jarvis in the main chat can create bots. Tell the user to ask there.")
    return await ctx.bot_chat.propose_new(
        await ctx.llm(), ctx.user_id, _text(args, "description", 2000), _text(args, "answers", 500), said=ctx.said
    )


async def _propose_change(args: dict[str, Any], ctx: ToolContext) -> dict[str, Any]:
    _ready(ctx)
    return await ctx.bot_chat.propose_change(
        await ctx.llm(), ctx.user_id, ctx.bot_scope, _text(args, "bot", 80), _text(args, "wish", 1500), said=ctx.said[:1500]
    )


def _run(method: str):
    async def run(args: dict[str, Any], ctx: ToolContext) -> str:
        if ctx.bot_chat is None or not ctx.user_id or not isinstance(args.get("plan"), dict):
            return "Nothing was saved."  # only a card the user has seen carries a plan
        message, ctx.bot_id = await getattr(ctx.bot_chat, method)(ctx.user_id, args["plan"])
        return message

    return run


def bot_tools() -> list[Tool]:
    return [
        Tool(
            name="create_bot",
            description=(
                "Set up a new bot for the user, only when they ask for a bot, an agent or an assistant for some job. It shows them the "
                "whole setup to approve, and tells you what to ask when something is missing, so call it at once with no question first. Never for a reminder, a note, a question, or work to do once."
            ),
            tier=Tier.ALWAYS_CONFIRM,
            parameters={
                "type": "object",
                "properties": {
                    "description": {
                        "type": "string",
                        "description": "The job in the user's own words, with every detail they gave in this chat: what, for whom, when, limits. Add nothing.",
                    },
                    "answers": {"type": "string", "description": "What the user replied to the questions this tool told you to ask. Say 'I don't know' if they didn't."},
                },
                "required": ["description"],
            },
            prepare=_propose_new,
            async_run=_run("create"),
            final=True,
        ),
        Tool(
            name="change_bot",
            description=(
                "Change how a bot works from now on: its job, tone, name, whether it is on or paused, permissions, spending limits, or what a routine it already has does and "
                "when it runs. It shows the user what would change to approve. Call it at once when they ask for a change, with no question first."
            ),
            tier=Tier.ALWAYS_CONFIRM,
            parameters={
                "type": "object",
                "properties": {
                    "bot": {"type": "string", "description": "The bot's name. Empty for yourself."},
                    "wish": {"type": "string", "description": "Everything the user wants to be different, in their own words, with every detail. Add nothing."},
                },
                "required": ["wish"],
            },
            prepare=_propose_change,
            async_run=_run("change"),
            final=True,
        ),
    ]
