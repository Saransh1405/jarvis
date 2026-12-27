"""What can start a routine besides the clock. Each kind is one class with the methods of Source."""

from dataclasses import dataclass, field
from datetime import datetime, timedelta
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
    events: dict[str, Event] = field(default_factory=dict)  # for the keys that can't be read later
    state: dict[str, Any] | None = None  # to compare with next time. None = as it was


class Source(Protocol):
    noun: str  # "email"
    every: timedelta  # time between two looks
    single: bool  # what waits is started before looking again, so changes add up instead of piling up
    most: int | None  # how many routines of this kind one user may have turned on
    tool: str  # a bot that may never use this tool may not be started by this either. "" = any bot may
    denied: str  # what to say then, after the bot's name

    async def ready(self, user_id: str) -> None:
        """Raises NotConnected."""

    async def start(self, user_id: str, trigger: dict[str, Any]) -> dict[str, Any] | None:
        """How it is now, to compare with later. Raises TriggerError when it can't be watched."""

    async def look(self, user_id: str, trigger: dict[str, Any], since: datetime, known, state: dict[str, Any] | None) -> Found:
        """What happened since then. known = async function: keys -> the ones already seen. Uses no AI."""

    async def read(self, user_id: str, key: str) -> Event:
        """Not called for the ones in Found.events."""

    async def latest(self, user_id: str, trigger: dict[str, Any], skill_id: str) -> Event | None:
        """The newest one that fits, to try a routine on."""
