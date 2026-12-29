"""Make a video within the user's plan, and keep it with their files.

It takes minutes, so in a chat the worker makes it: start() holds a place among the files and adds a job, and handle() fills
the place and tells the user. A background task has the time, so it uses make().
"""

import asyncio
import logging
import re
from dataclasses import dataclass
from datetime import date, datetime, timezone
from typing import Any

from jarvis_ai.billing.plans import PlanLimitError
from jarvis_ai.billing.service import Ticket
from jarvis_ai.channels.base import OutboundMessage
from jarvis_ai.files.look import RECORDINGS, FileError, on_disk, read_recording, recording_kind
from jarvis_ai.files.store import File
from jarvis_ai.jobs.models import ScheduledJob
from jarvis_ai.llm.files import OpenFile
from jarvis_ai.llm.usage import usage_scope
from jarvis_ai.observability.usage_meter import record_usage
from jarvis_ai.videos.providers import VideoError

logger = logging.getLogger(__name__)

VIDEO_JOB_KIND = "video_make"
TRIES = 3
SHAPES = {"wide": "16:9", "tall": "9:16"}
SHORTEST, LONGEST, USUAL = 3, 10, 8  # seconds
LONGEST_TO_CHANGE = 15
MOST_PICTURES = 5  # to start from
MOST_WORDS = 4000
MOST_SENT = 20_000_000  # bytes, of what it starts from
ABOUT_SIZE = 12_000_000  # of one video
MIME = "video/mp4"
NONE_MADE = (
    "no video was made, and it didn’t count toward the user’s limit. The video service may not allow this one. "
    "Tell the user, and offer to try it described another way."
)


@dataclass(frozen=True)
class Order:
    """What was asked for, checked."""

    name: str
    words: str
    shape: str
    seconds: int
    start_from: list[str]  # ids of files

    @property
    def content(self) -> dict[str, Any]:
        return {"description": self.words, "shape": self.shape, "seconds": self.seconds}


def clean_name(name: str) -> str:
    """Without an ending. Empty when nothing is left."""
    name = re.sub(r'[\\/:*?"<>|\x00-\x1f]', " ", name)
    return " ".join(re.sub(r"\.(?:mp4|mov|webm|m4v|avi)$", "", name.strip(), flags=re.IGNORECASE).split())[:80].strip(" .")


class Videos:
    def __init__(self, provider, files, billing, meter=None, notifier=None) -> None:
        self._provider = provider
        self._files = files
        self._billing = billing
        self._meter = meter
        self._notifier = notifier

    async def _check(self, user_id: str, name: str, words: str, shape: str | None, seconds: Any, start_from: list[str], where: dict) -> Order:
        """Before anything is counted or paid. Raises VideoError or LookupError, worded for the model, or PlanLimitError."""
        name, words = clean_name(name), words.strip()
        if not name:
            raise VideoError("give the video a short name.")
        if not words or len(words) > MOST_WORDS:
            raise VideoError(f"describe the video, in up to {MOST_WORDS} characters.")
        try:
            length = int(seconds or USUAL)
        except (TypeError, ValueError):
            length = 0
        if not SHORTEST <= length <= LONGEST:
            raise VideoError(f"a video can be {SHORTEST} to {LONGEST} seconds long. Offer the user that, or several short ones.")
        rows = await self._files.to_send(user_id, where["bot_id"], start_from, conversation_id=where["conversation_id"], task_id=where["task_id"])
        videos = [r for r in rows if r.mime.startswith("video/")]
        if other := next((r for r in rows if not r.mime.startswith(("image/", "video/"))), None):
            raise VideoError(f"“{other.name}” is not an image or a video.")
        if len(videos) > 1 or (videos and len(rows) > 1):
            raise VideoError("a change starts from one video, without other files.")
        if len(rows) > MOST_PICTURES:
            raise VideoError(f"a video can start from up to {MOST_PICTURES} images.")
        if sum(r.size for r in videos) > MOST_SENT:
            raise VideoError("that video is too large to change.")
        await self._files.check_room(user_id, ABOUT_SIZE)
        order = Order(name, words, SHAPES.get(shape or "") or "16:9", length, [r.id for r in rows])
        if videos:
            await self._open(user_id, order)  # says now when it is too long, not minutes later
        return order

    async def _open(self, user_id: str, order: Order) -> list[OpenFile]:
        opened = []
        for file_id in order.start_from:
            row = await self._files.get(user_id, file_id)
            if row.mime in RECORDINGS:
                row, data = await self._files.read(user_id, file_id)
                async with on_disk() as folder:
                    (path := folder / "video").write_bytes(data)
                    kind = recording_kind(data[:64])
                    if kind is None or await read_recording(path, kind, LONGEST_TO_CHANGE) is None:
                        raise VideoError(f"only a video of up to {LONGEST_TO_CHANGE} seconds can be changed.")
                opened.append(OpenFile(row.name, row.mime, data))
            else:
                opened.append(await self._files.tell(row, "", pdfs=False))
        return opened

    async def _film(self, user_id: str, order: Order) -> bytes:
        async def paid(usage) -> None:
            await record_usage(self._meter, operation="video", provider=self._provider.name, model=self._provider.model, usage=usage)

        with usage_scope("video", user_id=user_id):
            answer = await self._provider.make(order.words, order.shape, order.seconds, await self._open(user_id, order), paid=paid)
        if not answer.data or recording_kind(answer.data[:64]) != MIME:
            raise VideoError(NONE_MADE)
        return answer.data

    async def make(
        self, user_id: str, name: str, words: str, shape: str | None, seconds: Any, start_from: list[str], *,
        bot_id: str | None = None, conversation_id: str | None = None, task_id: str | None = None,
    ) -> File:
        """Make it now, which takes minutes. Raises VideoError, FileError, LookupError or PlanLimitError."""
        where = {"bot_id": bot_id, "conversation_id": conversation_id, "task_id": task_id}
        order = await self._check(user_id, name, words, shape, seconds, start_from, where)
        ticket, file = await self._billing.take_video(user_id), None
        try:
            for tried in range(1, TRIES + 1):
                try:
                    data = await self._film(user_id, order)
                    break
                except VideoError as exc:
                    if not exc.again or tried == TRIES:
                        raise
                    await asyncio.sleep(20 * tried)
            file = await self._files.keep_made(user_id, f"{order.name}.mp4", MIME, data, order.content, **where)
            return file
        finally:
            if file is None:
                await self._billing.give_back(ticket)

    async def start(
        self, jobs, user_id: str, name: str, words: str, shape: str | None, seconds: Any, start_from: list[str], *,
        bot_id: str | None = None, conversation_id: str | None = None,
    ) -> File:
        """Have the worker make it. The file is "waiting" until then. The same errors as make()."""
        order = await self._check(user_id, name, words, shape, seconds, start_from, {"bot_id": bot_id, "conversation_id": conversation_id, "task_id": None})
        ticket, row, added = await self._billing.take_video(user_id), None, False
        try:
            row = await self._files.hold_made(user_id, f"{order.name}.mp4", MIME, ABOUT_SIZE, order.content, bot_id=bot_id, conversation_id=conversation_id)
            await jobs.enqueue(
                kind=VIDEO_JOB_KIND, user_id=user_id, run_at=datetime.now(timezone.utc), dedupe_key=f"video:{row.id}", max_attempts=TRIES,
                payload={
                    "file_id": row.id, "conversation_id": conversation_id, "name": order.name, "words": order.words, "shape": order.shape,
                    "seconds": order.seconds, "start_from": order.start_from, "day": ticket.day.isoformat() if ticket else None,
                },
            )
            added = True
            return row
        finally:
            if not added:
                await self._billing.give_back(ticket)
                if row is not None:
                    await self._files.delete(user_id, row.id)

    async def handle(self, job: ScheduledJob) -> None:
        """The worker's part. Raising here has the job tried again a little later."""
        asked = job.payload
        order = Order(asked["name"], asked["words"], asked["shape"], asked["seconds"], asked["start_from"])
        ticket = Ticket(job.user_id, date.fromisoformat(asked["day"]), "video") if asked.get("day") else None
        try:
            row = await self._files.get(job.user_id, asked["file_id"])
        except LookupError:  # the user deleted it meanwhile
            await self._billing.give_back(ticket)
            return
        if row.status == "ready":  # the worker stopped right after making it
            return
        try:
            with usage_scope("video", bot_id=row.bot_id):
                data = await self._film(job.user_id, order)
            done = await self._files.fill_made(row, data)
        except VideoError as exc:
            if exc.again and job.attempts < job.max_attempts:
                raise
            why = "The video service is too busy right now. Try again later." if exc.again else (
                "The video service may not allow this one. You can describe it another way." if str(exc) == NONE_MADE
                else "The video service didn’t make it. Try again later."
            )
            await self._failed(row, ticket, why)
            return
        except (FileError, LookupError, PlanLimitError) as exc:
            await self._failed(row, ticket, str(exc))
            return
        except Exception:
            logger.exception("a video could not be made")
            await self._failed(row, ticket, "Something went wrong. Try again later.")
            return
        if done is None:  # deleted while it was being made. It was paid for, so it counts.
            return
        await self._tell(done, f"Your video “{done.name}” is ready.", files=[done.ref])

    async def _failed(self, row: File, ticket: Ticket | None, why: str) -> None:
        await self._files.delete(row.user_id, row.id)
        await self._billing.give_back(ticket)
        await self._tell(row, f"I couldn’t make the video “{row.name}”. {why} It didn’t count toward your limit.")

    async def _tell(self, row: File, text: str, files: list[dict] | None = None) -> None:
        if self._notifier is None:
            return
        try:  # they asked for it minutes ago, so it isn't held back at night
            await self._notifier.notify(
                row.user_id, "video", OutboundMessage(text=text, format="plain", files=files or []),
                dedupe_key=f"video:{row.id}", bypass_quiet_hours=True, ref_id=row.conversation_id,
            )
        except Exception:
            logger.exception("could not tell the user about a video")

    async def aclose(self) -> None:
        await self._provider.aclose()
