"""A bot: a named helper with its own job, chats, memory, tasks and daily spending limit."""

from dataclasses import dataclass, field
from datetime import datetime


class BotUnavailable(Exception):
    """The bot can't work right now. Worded for the user."""


@dataclass(frozen=True)
class Bot:
    id: str
    user_id: str
    name: str
    job: str = ""
    color: str = "#2038d6"
    is_main: bool = False
    paused: bool = False
    daily_limit_inr: int | None = None  # None = no limit
    run_limit_inr: int = 10  # the most one open-ended task may cost
    created_at: datetime | None = None
    rules: dict[str, str] = field(default_factory=dict)  # see policy/rules.py; missing = the default

    @property
    def scope(self) -> str | None:
        """What chats, memories, tasks and spending are filed under. The main bot's have no bot id."""
        return None if self.is_main else self.id


MAIN = Bot(id="", user_id="", name="Jarvis", is_main=True)


def bot_prompt(bot: Bot) -> str:
    """Who the model is speaking as. Empty for Jarvis with nothing changed."""
    if bot.is_main:
        lines = [f"The user calls you {bot.name}."] if bot.name != MAIN.name else []
    else:
        lines = [
            f"In this conversation you are {bot.name}, one of the user's bots, not JARVIS.",
            "You have your own memory. You cannot see their other bots' chats or memories.",
        ]
    if bot.job:
        lines.append(f"Your job, in the user's words: {bot.job}")
    return "\n".join(lines)
