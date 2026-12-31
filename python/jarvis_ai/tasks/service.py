"""Start, cancel, retry and approve tasks. The runner does the work; this decides when."""

from __future__ import annotations

import asyncio
import logging
from collections.abc import Awaitable, Callable
from datetime import datetime, timezone

from jarvis_ai.actions.edit import with_edits
from jarvis_ai.bots import BotUnavailable
from jarvis_ai.policy.rules import always_problem
from jarvis_ai.tasks.handover import TEAM_LABEL, report_back
from jarvis_ai.tasks.models import ACTIVE_STATUSES, StepSpec, Task
from jarvis_ai.tasks.planner import short_title
from jarvis_ai.tasks.runner import TaskRunner

logger = logging.getLogger(__name__)

TASK_JOB_KIND = "task_run"
MAX_NOTES = 10  # each can mean one more step

Dispatch = Callable[[Task], Awaitable[None]]


class TaskConflict(Exception):
    """The task or approval is not in a state that allows this."""


class JobDispatcher:
    """Hands the run to the durable job worker (`python -m jarvis_ai.jobs`)."""

    def __init__(self, jobs) -> None:
        self._jobs = jobs

    async def __call__(self, task: Task) -> None:
        await self._jobs.enqueue(
            kind=TASK_JOB_KIND,
            user_id=task.user_id,
            run_at=datetime.now(timezone.utc),
            payload={"task_id": task.id},
            max_attempts=3,
            # Another bot's task may be sent off a second time after a crash. Two runs at once would do everything twice.
            dedupe_key=f"handover:{task.id}" if task.parent_id and task.started_at is None else None,
        )


class InlineDispatcher:
    """Runs the task in this process. For local dev without a database, and tests."""

    def __init__(self, runner: TaskRunner) -> None:
        self._runner = runner
        self._running: set[asyncio.Task] = set()

    async def __call__(self, task: Task) -> None:
        job = asyncio.create_task(self._runner.run(task.user_id, task.id))
        self._running.add(job)
        job.add_done_callback(self._running.discard)

    async def drain(self) -> None:
        while self._running:
            await asyncio.gather(*list(self._running), return_exceptions=True)
            await asyncio.sleep(0)  # a finished one is only taken off the list after this


class TaskRunHandler:
    """Job worker handler for `task_run` jobs."""

    def __init__(self, runner: TaskRunner) -> None:
        self._runner = runner

    async def __call__(self, job) -> None:
        task_id = job.payload.get("task_id")
        if task_id:
            await self._runner.run(job.user_id, str(task_id))


class TaskService:
    def __init__(self, store, runner: TaskRunner, pending_actions, dispatch: Dispatch, billing=None, bots=None) -> None:
        self.store = store
        self._runner = runner
        self._pending = pending_actions
        self._dispatch = dispatch
        self._billing = billing
        self._bots = bots
        runner.dispatch = dispatch  # a task can start one for another bot

    async def create(
        self,
        user_id: str,
        request: str,
        *,
        bot_id: str | None = None,
        source: str = "user",
        title: str | None = None,
        steps: list[StepSpec] | None = None,
        skill_id: str | None = None,
        input: str | None = None,
    ) -> Task:
        """With steps, the planning call is skipped. input = what started it, see Task."""
        text = request.strip()
        scope = await self._check_bot(user_id, bot_id)
        await self._count(user_id, "task")
        task = await self.store.create(
            user_id, title or short_title(text), text, bot_id=scope, source=source, skill_id=skill_id, input=input
        )
        if steps:
            await self.store.add_steps(task.id, steps)
        await self._dispatch(task)
        return task

    async def get(self, user_id: str, task_id: str) -> Task | None:
        return await self.store.get(user_id, task_id)

    async def list(self, user_id: str, status: str | None = None, limit: int = 50, pinned_too: bool = False) -> list[Task]:
        return await self.store.list_for_user(user_id, status=status, limit=limit, pinned_too=pinned_too)

    async def pin(self, user_id: str, task_id: str, pinned: bool) -> Task:
        """Only a task that wrote something. Raises LookupError otherwise."""
        if not await self.store.pin(user_id, task_id, pinned):
            raise LookupError(task_id)
        return await self._require(user_id, task_id)

    async def cancel(self, user_id: str, task_id: str) -> Task:
        task = await self._require(user_id, task_id)
        if task.status not in ACTIVE_STATUSES:
            raise TaskConflict(f"task already {task.status}")
        waiting = task.waiting_step()
        if not await self.store.transition(
            task.id, ACTIVE_STATUSES, "cancelled", result="Stopped. You cancelled it.", finished_at=_now()
        ):
            raise TaskConflict("task changed, try again")
        if waiting is not None:
            await self.store.update_step(waiting.id, status="skipped", finished_at=_now())
            if waiting.action_id and self._pending is not None:
                await self._pending.set_status(waiting.action_id, user_id, "rejected")
        await self._runner.tidy_browser(user_id, task_id)
        if TEAM_LABEL in task.sources:
            for child in await self.store.children(user_id, [task.id]):
                if child.status in ACTIVE_STATUSES:
                    try:
                        await self.cancel(user_id, child.id)
                    except TaskConflict:
                        pass  # it ended just now
        await self._report_back(user_id, task_id)
        return await self._require(user_id, task_id)

    async def add_note(self, user_id: str, task_id: str, text: str) -> Task:
        """Something the user wants to change or add while the task is going. The runner reads it before the next step."""
        task = await self._require(user_id, task_id)
        note = {"text": text.strip(), "at": _now().isoformat()}
        if not await self.store.add_note(user_id, task.id, note, ACTIVE_STATUSES, MAX_NOTES):
            task = await self._require(user_id, task_id)
            if task.status in ACTIVE_STATUSES:
                raise TaskConflict(f"You’ve changed this task {MAX_NOTES} times, which is the most it can take. Stop it and start again with all of it.")
            raise TaskConflict("This task has already ended, so it can’t be changed. Start a new one instead.")
        return await self._require(user_id, task_id)

    async def retry(self, user_id: str, task_id: str) -> Task:
        task = await self._require(user_id, task_id)
        if task.status != "failed":
            raise TaskConflict("only a stopped task can be tried again")
        await self._check_bot(user_id, task.bot_id)
        await self._count(user_id, "retry")
        for step in task.steps:
            if step.status == "failed":
                await self.store.update_step(step.id, status="pending", output=None, finished_at=None, action_id=None)
        if not await self.store.transition(task.id, ("failed",), "queued", error=None, finished_at=None):
            raise TaskConflict("task changed, try again")
        task = await self._require(user_id, task_id)
        await self._dispatch(task)
        return task

    async def approve_action(
        self, action_id: str, user_id: str, *, always: bool = False, edits: dict[str, str] | None = None
    ) -> dict | None:
        """Approve a task's waiting step. always = and stop asking about this kind of action. edits = texts the user rewrote.
        Returns None when the action is not a task's. Raises EditError or TaskConflict."""
        record = await self._task_action(action_id, user_id)
        if record is None:
            return None
        if record.status != "pending":
            raise TaskConflict(f"action already {record.status}")
        if always and (problem := always_problem(record.tool_name)):
            raise TaskConflict(problem)
        record, note = with_edits(record, edits)
        task = await self.store.get(user_id, record.task_id)
        if task is not None:
            try:
                await self._check_bot(user_id, task.bot_id)
            except BotUnavailable as exc:
                raise TaskConflict(str(exc)) from exc
        if not await self._pending.set_status(action_id, user_id, "executing"):
            raise TaskConflict("action already resolved")
        try:
            if always and self._bots is not None and task is not None:
                await self._bots.always_allow(user_id, task.bot_id, record.tool_name)
            if self._runner.is_interactive(record.tool_name):
                return await self._hand_over(record)
            outcome = await self._runner.resume_after_approval(record, note)
        except LookupError as exc:
            await self._pending.set_status(action_id, user_id, "expired", only_if="executing")
            raise TaskConflict(str(exc)) from exc
        except Exception:
            await self._pending.set_status(action_id, user_id, "pending", only_if="executing")
            raise
        await self._pending.set_status(action_id, user_id, "executed", only_if="executing")
        if outcome.status == "done" and await self.store.transition(record.task_id, ("waiting",), "queued"):
            task = await self.store.get(user_id, record.task_id)
            if task is not None:
                await self._dispatch(task)
        await self._report_back(user_id, record.task_id)
        return {
            "action_id": action_id,
            "task_id": record.task_id,
            "status": "executed",
            "message": outcome.output or "Approved. I'm carrying on with the task.",
        }

    async def _hand_over(self, record) -> dict:
        """Browsing on after a yes can take minutes, so the task's own run does it, not this request."""
        task = await self.store.get(record.user_id, record.task_id)
        step = task.waiting_step() if task is not None else None
        if task is None or task.status != "waiting" or step is None or step.action_id != record.id:
            raise LookupError("task is not waiting for this approval")
        await self.store.update_step(step.id, status="running", ask=None)
        if not await self.store.transition(task.id, ("waiting",), "queued"):
            raise LookupError("task is not waiting for this approval")
        await self._dispatch(task)
        return {
            "action_id": record.id,
            "task_id": task.id,
            "status": "approved",
            "message": "Approved. I’m carrying on with the task.",
        }

    async def reject_action(self, action_id: str, user_id: str) -> dict | None:
        record = await self._task_action(action_id, user_id)
        if record is None:
            return None
        if record.status != "pending":
            raise TaskConflict(f"action already {record.status}")
        if not await self._pending.set_status(action_id, user_id, "rejected"):
            raise TaskConflict("action already resolved")
        try:
            await self._runner.reject(record)
        except LookupError:
            pass  # the task already moved on (e.g. cancelled); the action is rejected either way
        await self._report_back(user_id, record.task_id)
        return {
            "action_id": action_id,
            "task_id": record.task_id,
            "status": "rejected",
            "message": f"Cancelled `{record.tool_name}`.",
        }

    async def _report_back(self, user_id: str, task_id: str) -> None:
        """If it was working for another task and has ended, that one goes on."""
        await report_back(self.store, self._dispatch, await self.store.get(user_id, task_id))

    async def _task_action(self, action_id: str, user_id: str):
        if self._pending is None or not user_id:
            return None
        try:
            record = await self._pending.get_for_user(action_id, user_id)
        except Exception:
            return None  # not a valid id for this store; let the chat path report it
        if record is None or not getattr(record, "task_id", None):
            return None
        return record

    async def _check_bot(self, user_id: str, bot_id: str | None) -> str | None:
        """What the task is filed under. Raises LookupError or BotUnavailable if the bot can't take it."""
        if self._bots is None or not user_id:
            return bot_id
        return (await self._bots.ready(user_id, bot_id)).scope

    async def _count(self, user_id: str, kind: str) -> None:
        """Raises PlanLimitError once the user's plan has none left today."""
        if self._billing is not None:
            await self._billing.take(user_id, kind)

    async def _require(self, user_id: str, task_id: str) -> Task:
        task = await self.store.get(user_id, task_id)
        if task is None:
            raise LookupError("task not found")
        return task


def _now() -> datetime:
    return datetime.now(timezone.utc)
