"""Give part of a task to another of the user's bots. What happens then is in tasks/handover.py."""

from typing import Any

from jarvis_ai.policy.policy import Tier
from jarvis_ai.tools.base import Tool
from jarvis_ai.tools.context import ToolContext

GIVE_TOOL = "give_to_bot"
WORK_LIMIT = 4_000


def _plain(name: str) -> str:
    words = name.casefold().replace("’", "'").split()
    return " ".join(w for w in words if w not in ("the", "bot"))


def _pick(name: str, team: list[Any]) -> Any | None:
    """The bot with this name. "Research" is Research bot, when no other fits."""
    exact = [b for b in team if b.name.casefold() == name.strip().casefold()]
    fits = exact or [b for b in team if _plain(b.name) == _plain(name)]
    return fits[0] if len(fits) == 1 or exact else None


async def _give(args: dict[str, Any], ctx: ToolContext) -> str:
    if not ctx.task_id or not ctx.team:
        return "Error: there is no other bot that can take this now. Do it yourself."
    if ctx.wait is not None:
        return "Error: this step already waits for an email. Give the work away after it came."
    work = str(args.get("work") or "").strip()
    if not work:
        return "Error: say in 'work' what the other bot should do."
    bot = _pick(str(args.get("bot") or ""), ctx.team)
    if bot is None:
        return f"Error: no bot has that name. You can give work to: {', '.join(b.name for b in ctx.team)}."
    ctx.handover = {"bot_id": bot.id, "bot": bot.name, "work": work[:WORK_LIMIT]}
    return f"{bot.name} is working on it. This task goes on when it has finished."


def team_tools() -> list[Tool]:
    return [
        Tool(
            name=GIVE_TOOL,
            description=(
                "Give one part of the work to another of the user's bots and get its answer back. The bots, their jobs and what they can use are listed "
                "under 'The user's other bots'. It waits until the other bot has finished, so give away one thing at a time. The other bot sees only "
                "what you write in 'work'."
            ),
            tier=Tier.SAFE,
            parameters={
                "type": "object",
                "properties": {
                    "bot": {"type": "string", "description": "The bot's name, exactly as listed."},
                    "work": {
                        "type": "string",
                        "description": "What it should do and hand back, on its own in full: the subject, every name, number, date, limit and link that "
                        "matters. Only this part, not what you do with the answer. Leave out private things it doesn't need.",
                    },
                },
                "required": ["bot", "work"],
            },
            async_run=_give,
        )
    ]
