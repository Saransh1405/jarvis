"""What the triggers of connected apps share. They look through the connection the user already has, with the app's own reading tools."""

from datetime import datetime, timedelta
from typing import Any

from jarvis_ai.apps.catalog import App
from jarvis_ai.apps.service import AppError, AppsService
from jarvis_ai.triggers.base import NotConnected, TriggerError

MAX_SHOWN = 12_000  # characters the bot is shown
CLOSE = timedelta(seconds=60)  # the app's clock and ours, plus the time its answer takes


def moment(raw: Any) -> datetime | None:
    try:
        return datetime.fromisoformat(str(raw))
    except ValueError:
        return None


def own(times: list[datetime], at: datetime) -> bool:
    """Whether what happened then was Jarvis's own doing."""
    return any(abs(at - t) <= CLOSE for t in times)


def cut(text: str, limit: int = MAX_SHOWN) -> str:
    return text if len(text) <= limit else text[:limit].rstrip() + "\n(The rest is cut off.)"


class AppSource:
    app: App
    every = timedelta(minutes=2)
    most = None

    def __init__(self, apps: AppsService | None) -> None:
        self._apps = apps

    @property
    def denied(self) -> str:
        return f"isn’t allowed to see your {self.app.name}. Change that on its page in Bots."

    async def ready(self, user_id: str) -> None:
        if self._apps is None or self.app not in self._apps.apps:
            raise NotConnected(f"{self.app.name} isn’t set up on this server yet.")
        if not await self._apps.connected(user_id, self.app):
            raise NotConnected(f"Jarvis can’t see your {self.app.name}. Connect it in Apps.")

    async def _ask(self, user_id: str, tool: str, args: dict[str, Any]) -> str:
        """Only for tools that read."""
        await self.ready(user_id)
        try:
            return await self._apps.read(user_id, self.app, tool, args)
        except AppError as exc:
            await self.ready(user_id)  # access can end during the call
            raise TriggerError(str(exc)) from exc

    async def _own(self, user_id: str, since: datetime) -> dict[str, list[datetime]]:
        """What Jarvis made or changed there itself: its id without dashes -> when."""
        return await self._apps.changed(user_id, self.app, since - 2 * CLOSE)
