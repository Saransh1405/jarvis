"""Something the worker looks at often, in the background, so a slow app never holds up reminders."""

import asyncio
import logging

logger = logging.getLogger(__name__)


class Poller:
    what = ""  # for the log

    def __init__(self) -> None:
        self._running: asyncio.Task | None = None

    async def check_due(self) -> int:
        raise NotImplementedError

    def poke(self) -> None:
        """Look now, unless the last look is still going."""
        if self._running is None or self._running.done():
            self._running = asyncio.create_task(self._quietly())

    async def stop(self) -> None:
        if self._running is not None:
            self._running.cancel()
            await asyncio.gather(self._running, return_exceptions=True)

    async def _quietly(self) -> None:
        try:
            await self.check_due()
        except Exception:
            logger.exception("could not look for %s", self.what)
