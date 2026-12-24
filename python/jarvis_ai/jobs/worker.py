"""One claim cycle. The process loop lives in jarvis_ai.jobs.__main__."""

import asyncio
import logging
from collections.abc import Awaitable, Callable
from datetime import datetime, timezone

from jarvis_ai.jobs.models import ScheduledJob
from jarvis_ai.llm.usage import usage_scope

logger = logging.getLogger(__name__)

JobHandler = Callable[[ScheduledJob], Awaitable[None]]


async def run_once(
    queue,
    handlers: dict[str, JobHandler],
    *,
    now: datetime | None = None,
    lease_seconds: int = 60,
    batch_size: int = 20,
    skip: tuple[str, ...] = (),
) -> int:
    moment = now or datetime.now(timezone.utc)
    jobs = await queue.claim(moment, lease_seconds, batch_size, skip=skip)
    for job in jobs:
        await _run_job(queue, handlers, job, moment)
    return len(jobs)


async def _run_job(queue, handlers: dict[str, JobHandler], job: ScheduledJob, moment: datetime) -> None:
    handler = handlers.get(job.kind)
    try:
        if handler is None:
            raise RuntimeError(f"no handler for job kind {job.kind}")
        with usage_scope(
            job.kind,
            user_id=job.user_id,
            conversation_id=job.payload.get("conversation_id"),
        ):
            await handler(job)
        await queue.complete(job.id)
    except Exception as exc:
        logger.exception("job %s kind=%s failed", job.id, job.kind)
        await queue.fail(job, str(exc), moment)


class TaskLane:
    """Runs slow jobs side by side, holding each job's lease for as long as it takes."""

    def __init__(self, queue, handlers: dict[str, JobHandler], *, kinds: tuple[str, ...], lease_seconds: int, slots: int):
        self._queue = queue
        self._handlers = handlers
        self._kinds = kinds
        self._lease = lease_seconds
        self._slots = slots
        self._running: set[asyncio.Task] = set()

    async def fill(self) -> int:
        """Start as many waiting jobs as there are free places. Returns at once."""
        free = self._slots - len(self._running)
        if free < 1:
            return 0
        jobs = await self._queue.claim(datetime.now(timezone.utc), self._lease, free, only=self._kinds)
        for job in jobs:
            work = asyncio.create_task(self._work(job))
            self._running.add(work)
            work.add_done_callback(self._running.discard)
        return len(jobs)

    async def _work(self, job: ScheduledJob) -> None:
        holding = asyncio.create_task(self._hold(job))
        try:
            await _run_job(self._queue, self._handlers, job, datetime.now(timezone.utc))
        finally:
            holding.cancel()

    async def _hold(self, job: ScheduledJob) -> None:
        while True:
            await asyncio.sleep(self._lease / 3)
            try:
                await self._queue.extend(job.id, self._lease)
            except Exception:
                logger.exception("could not extend the lease of job %s", job.id)

    async def drain(self) -> None:
        while self._running:
            await asyncio.gather(*list(self._running), return_exceptions=True)

    async def stop(self) -> None:
        """Unfinished jobs are picked up again once their lease runs out."""
        for work in list(self._running):
            work.cancel()
        await self.drain()


async def ping_handler(job: ScheduledJob) -> None:
    """Test and heartbeat-style job. Succeeds unless payload says otherwise."""
    if job.payload.get("fail"):
        raise RuntimeError(str(job.payload.get("error") or "ping failed"))
