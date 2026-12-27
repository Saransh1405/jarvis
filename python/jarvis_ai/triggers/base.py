"""What can start a routine besides the clock. Each kind is one class with the methods of Source."""

from dataclasses import dataclass, field
from datetime import datetime
from typing import Any, Protocol


class TriggerError(Exception):
    """Worded for the user."""


class NotConnected(TriggerError):
    """Looking can't work until the user does something."""


@dataclass(frozen=True)
class Event:
    title: str  # for the user, such as the email's subject
    text: str  # for the model, with other people's words marked as such


@dataclass(frozen=True)
class Found:
    match: list[str] = field(default_factory=list)  # event keys, oldest first
    skip: list[str] = field(default_factory=list)  # seen, but not wanted
    more: bool = False  # there was too much for one look


class Source(Protocol):
    noun: str  # "email"
    tool: str  # a bot that may never use this tool may not be started by this either
    denied: str  # what to say then, after the bot's name

    async def ready(self, user_id: str) -> None:
        """Raises NotConnected."""

    async def look(self, user_id: str, trigger: dict[str, Any], since: datetime, known) -> Found:
        """What happened since then. known = async function: keys -> the ones already seen. Uses no AI."""

    async def read(self, user_id: str, key: str) -> Event: ...

    async def latest(self, user_id: str, trigger: dict[str, Any]) -> Event | None:
        """The newest one that fits, to try a routine on."""
