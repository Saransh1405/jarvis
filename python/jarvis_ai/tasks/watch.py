"""Tasks that sleep until someone answers an email, or another bot has done its part. Looking for the answer uses no AI."""

import asyncio
import logging
from datetime import datetime, timedelta, timezone
from typing import Any

from jarvis_ai.channels.base import OutboundMessage
from jarvis_ai.google import GoogleError, gmail
from jarvis_ai.jobs.poller import Poller
from jarvis_ai.tasks.handover import is_handover, take_back
from jarvis_ai.tasks.models import FINAL_STATUSES, Task, TaskStep
from jarvis_ai.tools.outside import outside_text

logger = logging.getLogger(__name__)

WAIT_TOOL = "wait_for_reply"
REPLY_ASK = "email_reply"  # what the user is shown once the answer is here; not a tool
FIRST_CHECK = timedelta(minutes=1)
AGENT_PAUSE = timedelta(minutes=5)  # Google's agent servers allow only so many calls a day
LEASE = timedelta(minutes=5)  # another look, should this process die in the middle of one
BATCH = 20
PREVIEW = 300


def _now() -> datetime:
    return datetime.now(timezone.utc)


def wait_ask(task: Task, wait: dict[str, Any], now: datetime | None = None) -> dict[str, Any]:
    """What a sleeping step remembers. Answers count from the start of the task, or from the last answer."""
    now = now or _now()
    earlier = [s.finished_at for s in task.steps if s.status == "done" and s.finished_at and (s.ask or {}).get("tool_name") == WAIT_TOOL]
    since = max(earlier, default=None) or task.started_at or now
    return {
        "tool_name": WAIT_TOOL,
        "arguments": {"from": wait["from"]},
        "since": since.isoformat(),
        "began": now.isoformat(),
        "until": (now + timedelta(days=wait["days"])).isoformat(),
    }


def _pause(waited: timedelta) -> timedelta:
    if waited < timedelta(hours=1):
        return timedelta(minutes=1)
    return timedelta(minutes=5 if waited < timedelta(days=1) else 15)


class ReplyWatcher(Poller):
    what = "email replies"

    def __init__(self, store, *, google, pending_actions, dispatch, notifier=None) -> None:
        super().__init__()
        self._store = store
        self._google = google
        self._pending = pending_actions
        self._dispatch = dispatch
        self._notifier = notifier

    async def check_due(self) -> int:
        tasks = await self._store.claim_watching(_now(), LEASE, BATCH)
        results = await asyncio.gather(*(self._check(t) for t in tasks), return_exceptions=True)
        for task, result in zip(tasks, results):
            if isinstance(result, Exception):
                logger.error("could not check task %s for a reply", task.id, exc_info=result)
        return len(tasks)

    async def _check(self, task: Task) -> None:
        step = task.waiting_step()
        if step is None:  # the answer was saved, but this process died before the task went on
            await self._carry_on(task)
            return
        ask = step.ask or {}
        if is_handover(step):
            await self._look_at_helper(task, ask["child_id"])
            return
        if ask.get("tool_name") == REPLY_ASK:
            await self._store.transition(task.id, ("watching",), "waiting")
            return
        senders = ask["arguments"]["from"]
        try:
            if self._google is None:
                raise GoogleError("Google is not set up on this server.")
            mail = await gmail.find_reply(self._google, task.user_id, senders, datetime.fromisoformat(ask["since"]))
        except GoogleError as exc:
            status = await self._google.status(task.user_id) if self._google is not None else {}
            if status.get("status") != "active" or not status.get("gmail"):
                await self._give_up(task, step, f"I can’t look for the reply any more. {exc}")
                return
            logger.warning("could not check task %s for a reply: %s", task.id, exc)
            mail = None  # Google is having a moment: look again later
        now = _now()
        if mail is not None:
            await self._arrived(task, step, mail)
        elif now >= datetime.fromisoformat(ask["until"]):
            days = (now - datetime.fromisoformat(ask["began"])).days
            await self._give_up(
                task, step, f"No reply from {' or '.join(senders)} in {days} day{'s' if days != 1 else ''}, so I stopped waiting."
            )
        else:
            pause = _pause(now - datetime.fromisoformat(ask["began"]))
            if getattr(self._google, "agent", False):
                pause = max(pause, AGENT_PAUSE)
            await self._store.update(task.id, check_at=now + pause)

    async def _look_at_helper(self, task: Task, child_id: str) -> None:
        """The other bot's task wakes this one itself. This is for when it couldn't, or never started."""
        child = await self._store.get(task.user_id, child_id)
        if child is None or child.status in FINAL_STATUSES:
            await take_back(self._store, self._dispatch, task, child)
            return
        if child.status == "queued" and child.started_at is None:
            await self._dispatch(child)
        await self._store.update(task.id, check_at=_now() + FIRST_CHECK)

    async def _arrived(self, task: Task, step: TaskStep, mail: dict[str, Any]) -> None:
        text = mail["text"] or "(no text)"
        if task.goal is not None or any(s.status == "pending" for s in task.steps):
            files = f"\nAttachments: {', '.join(mail['attachments'])}" if mail["attachments"] else ""
            said = f"From: {mail['from']}\nSubject: {mail['subject']}\nMessage id: {mail['id']}{files}\n\n{text}"
            await self._store.update_step(step.id, status="done", output=outside_text(said), finished_at=_now())
            await self._carry_on(task)
        else:
            shown = {"from": mail["from"], "subject": mail["subject"], "attachments": mail["attachments"], "message": text}
            action_id = await self._pending.create(
                user_id=task.user_id,
                tool_call_id=f"task_{step.id}",
                tool_name=REPLY_ASK,
                arguments=shown,
                messages=[],
                conversation_id=None,
                task_id=task.id,
            )
            await self._store.update_step(
                step.id, action_id=action_id, ask={"action_id": action_id, "tool_name": REPLY_ASK, "arguments": shown}
            )
            if not await self._store.transition(task.id, ("watching",), "waiting"):
                await self._pending.set_status(action_id, task.user_id, "rejected")  # stopped by the user just now
                return
        preview = text if len(text) <= PREVIEW else text[:PREVIEW].rstrip() + "…"
        await self._tell(task, f"{mail['from']} replied: {mail['subject']}\n{preview}\nIt’s in Tasks.", f"{step.id}:{mail['id']}")

    async def _carry_on(self, task: Task) -> None:
        if await self._store.transition(task.id, ("watching",), "queued"):
            await self._dispatch(task)

    async def _give_up(self, task: Task, step: TaskStep, why: str) -> None:
        now = _now()
        if not await self._store.transition(task.id, ("watching",), "failed", error=why, finished_at=now):
            return
        await self._store.update_step(step.id, status="failed", output=why, finished_at=now)
        await self._tell(task, f"{task.title}\n{why}", f"{step.id}:stopped:{now.isoformat()}")

    async def _tell(self, task: Task, text: str, key: str) -> None:
        if self._notifier is None:
            return
        try:  # the user asked to be told, so quiet hours don't apply
            await self._notifier.notify(
                task.user_id,
                "task",
                OutboundMessage(text=text, format="plain"),
                dedupe_key=f"task:{key}",
                bypass_quiet_hours=True,
                ref_id=task.id,
            )
        except Exception:
            logger.exception("could not tell the user about task %s", task.id)
