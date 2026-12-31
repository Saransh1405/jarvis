"""Keep, open and delete the files a user attaches and the ones Jarvis makes, within their plan."""

import asyncio
import json
import logging
import math
import re
import time
from base64 import b64decode, b64encode
from collections.abc import Awaitable, Callable
from pathlib import Path
from typing import Any

from jarvis_ai.billing.plans import PlanLimitError
from jarvis_ai.files.look import (
    IMAGES, OFFICE, OLD_OFFICE, PDF, READABLE, RECORDINGS, TEXT_CHARS, FileError, Recording, add_up, check_image, is_old_office, kind_of, on_disk,
    plain_mime, read_office, read_pdf, read_recording, recording_kind, shrink,
)
from jarvis_ai.files.storage import StorageError
from jarvis_ai.files.store import File, Made, Part
from jarvis_ai.files.transcribe import HearError, Line, as_parts, clock
from jarvis_ai.llm.files import OpenFile
from jarvis_ai.llm.usage import usage_scope
from jarvis_ai.memory.embeddings import EmbeddingError
from jarvis_ai.observability.usage_meter import record_usage
from jarvis_ai.rag.pipeline import by_words, fill, together, written

logger = logging.getLogger(__name__)

MB = 1_000_000
MAX_ATTACHED = 5  # in one message
MAX_NAME = 200
SENT_BYTES = 20 * MB  # of files in one request to a model; bigger PDFs go as text
SWEEP_SECONDS = 300
PAGE_CHARS = 3000  # an Office file has no pages of its own, so this much text counts as one
WHOLE_CHARS = 18_000  # an Office file up to this long goes to the model whole; of a longer one, what fits the question
EMBED_AT_ONCE = 64
EMBED_AGAIN_SECONDS = 300
WHOLE_RECORDING = 60_000  # about an hour of talk. People mostly ask what was said in all of it.
LARGEST_IN_MEMORY = 50 * MB  # everything but recordings
FINISH_SECONDS = 50  # a request may not take longer on its way through the servers in front
KEEP_ANSWER_SECONDS = 300
HEAR_AT_ONCE = 4
NOT_READABLE = "I can read PDFs, Word, Excel, PowerPoint and CSV files, and PNG, JPEG, WebP and GIF images."
ALSO_RECORDINGS = f"{NOT_READABLE[:-1]}. I can also listen to recordings, such as MP3, M4A and WAV, and watch MP4, MOV and WebM videos."
SUMS = "The sums were worked out by code from every row, so use them and never add rows up yourself. For a sum for each group, such as each region, use add_up_sheet."
LONG = (
    "It is long, so you only see what is in it and the parts that best match the question. Use search_file to look for more before you "
    "say that something isn’t there. Never count or add up from the parts you see: use add_up_sheet, which reads every row."
)
LONG_RECORDING = (
    "It is long, so you only see the start and the parts that best match the question. Use search_file to look for more before you say that "
    "something wasn’t said, and tell the user you haven’t read all of it if they ask about the whole."
)
LONG_PDF = (
    "It is long, so you only see the start and the parts that best match the question. Ask again with other words before you say "
    "that something isn’t there, and never count or add up from these parts."
)
SCAN_CHARS = 60  # a page with less text than this is a picture of a page
_PAGE = re.compile(r"\[Page \d+\]\s*")
CAN_NOT_LISTEN = "I couldn’t listen to that right now. Try again in a few minutes."
STORAGE_DOWN = "Files aren’t working right now. Try again in a minute."


def size_words(size: int) -> str:
    return f"{size / 1000 / MB:g} GB" if size >= 1000 * MB else f"{size / MB:.1f} MB".replace(".0 ", " ")


def _clean(name: str) -> str:
    return " ".join("".join(c for c in name if c.isprintable()).split())[:MAX_NAME] or "File"


def _is_long(parts: list[Part], whole: int = WHOLE_CHARS) -> bool:
    return sum(len(p.text) for p in parts) > whole


def _pages(parts: list[Part], whole: int = WHOLE_CHARS) -> int:
    """What it takes up in one request. Never more than its whole length or what a long one is cut to."""
    return max(1, math.ceil(min(sum(len(p.text) for p in parts), whole) / PAGE_CHARS))


def _stills_key(file_id: str) -> str:
    return f"{file_id}.stills"


class Files:
    def __init__(self, store, storage, billing, embedder=None) -> None:
        self._store = store
        self.storage = storage
        self._billing = billing
        self._embedder = embedder
        self.images = None  # set by build_images when making pictures is set up
        self.videos = None  # set by build_videos when making them is set up
        self.transcriber = None  # set by build_recordings when listening to recordings is set up
        self.meter = None
        self.skills = None  # the Skills service; set after both exist, since a bot may also use the files in its skills
        self._finishing: dict[tuple[str, str], asyncio.Task[File]] = {}
        self._listening = asyncio.Semaphore(2)
        self._embed_after = -float(EMBED_AGAIN_SECONDS)
        self._looking = asyncio.Semaphore(2)  # whole files are in memory while they are looked at
        self._swept = -float(SWEEP_SECONDS)

    # ---------- adding ----------

    @property
    def _readable(self) -> set[str]:
        return READABLE if self.transcriber is None else {*READABLE, *RECORDINGS}

    @property
    def _can_read(self) -> str:
        return NOT_READABLE if self.transcriber is None else ALSO_RECORDINGS

    async def _add(self, user_id: str, name: str, mime: str, size: int, source: str, made: Made | None = None) -> File:
        name = _clean(name)
        if source != "made" and mime not in self._readable:
            raise FileError(f"I can’t read that kind of file yet. {self._can_read}")
        if size < 1:
            raise FileError("That file is empty.")
        limits = await self._billing.file_limits(user_id)
        if mime not in RECORDINGS and size > min(LARGEST_IN_MEMORY, limits.largest):
            raise PlanLimitError(
                f"Files can be up to {size_words(limits.largest)} on the {limits.plan.name} plan.{limits.more}" if size > limits.largest
                else f"Only recordings and videos can be over {size_words(LARGEST_IN_MEMORY)}."
            )
        if size > limits.largest:
            raise PlanLimitError(f"Files can be up to {size_words(limits.largest)} on the {limits.plan.name} plan.{limits.more}")
        row = await self._store.add(user_id, name, mime, size, source, limits.space, made)
        if row is None:
            raise self._full(limits)
        return row

    async def check_room(self, user_id: str, size: int) -> None:
        """Raises PlanLimitError when that many bytes won't fit, before something is made that can't be kept."""
        limits = await self._billing.file_limits(user_id)
        if limits.space is not None and await self._store.used(user_id) + size > limits.space:
            raise self._full(limits)

    @staticmethod
    def _full(limits) -> PlanLimitError:
        return PlanLimitError(f"That doesn’t fit in your {size_words(limits.space)} of space. Delete some in Files.{limits.more}")

    async def start(self, user_id: str, name: str, mime: str, size: int) -> dict:
        """Hold a place for a file, and say where the browser can send it."""
        row = await self._add(user_id, name, plain_mime(mime), size, "upload")
        return {"id": row.id, "upload": self.storage.upload_link(row.id, row.name, row.mime, row.size)}

    async def finish(self, user_id: str, file_id: str) -> File:
        """The browser says it has sent the file. Look at what really arrived.

        A long recording takes longer than one request may. Then the file is still "waiting", and the browser asks again.
        """
        key = (user_id, file_id)
        if (work := self._finishing.get(key)) is None:
            row = await self.get(user_id, file_id)
            if row.status == "ready":
                return row
            if (work := self._finishing.get(key)) is None:
                work = self._finishing[key] = asyncio.create_task(self._finish(row))
                work.add_done_callback(lambda done: self._finished(key, done))
        done, _ = await asyncio.wait({work}, timeout=FINISH_SECONDS)
        if not done:
            return await self.get(user_id, file_id)
        self._finishing.pop(key, None)
        return work.result()

    def _finished(self, key: tuple[str, str], work: asyncio.Task) -> None:
        """Keep a problem until the browser asks again. It may never."""
        if not work.cancelled():
            work.exception()
        asyncio.get_running_loop().call_later(KEEP_ANSWER_SECONDS, self._finishing.pop, key, None)

    async def _finish(self, row: File) -> File:
        try:
            size = await self.storage.size(row.id)
            if size is None:
                raise FileError("The upload didn’t finish. Try again.", 409)
            if size != row.size:
                raise FileError("The upload was damaged on the way. Try again.")
            if row.mime in RECORDINGS:
                return await self._check_recording(row)
            async with self._looking:
                return await self._check(row, await self.storage.read(row.id))
        except (FileError, PlanLimitError) as exc:
            if getattr(exc, "status_code", None) != 409:
                await self.delete(row.user_id, row.id)
            raise
        except StorageError as exc:
            logger.error("could not finish an upload: %s", exc)
            raise FileError(STORAGE_DOWN, 503) from None

    async def from_email(
        self, user_id: str, name: str, data: bytes, *,
        bot_id: str | None = None, conversation_id: str | None = None, task_id: str | None = None,
    ) -> File:
        """Keep a file that came with an email. Opening it again doesn't keep it twice."""
        for row in await self._store.list(user_id):
            if (row.source, row.bot_id, row.name, row.size) == ("email", bot_id, _clean(name), len(data)):
                try:
                    if await self.storage.read(row.id) == data:
                        return await self._store.used_in(row.id, conversation_id, task_id) or row
                except StorageError as exc:
                    logger.warning("could not compare a file: %s", exc)
        return await self.save(user_id, name, data, "email", Made({}, bot_id, conversation_id, task_id))

    async def save(self, user_id: str, name: str, data: bytes, source: str, made: Made | None = None) -> File:
        """Keep a file that is already here, such as one from Telegram."""
        if is_old_office(data):
            raise FileError(OLD_OFFICE)
        row = await self._add(user_id, name, kind_of(data, name) or "", len(data), source, made)
        try:
            await self.storage.write(row.id, row.name, row.mime, data)
            if row.mime in RECORDINGS:
                return await self._check_recording(row)
            async with self._looking:
                return await self._check(row, data)
        except (FileError, PlanLimitError):
            await self.delete(user_id, row.id)
            raise
        except StorageError as exc:
            logger.error("could not save a file: %s", exc)
            await self.delete(user_id, row.id)
            raise FileError(STORAGE_DOWN, 503) from None

    async def keep_made(
        self, user_id: str, name: str, mime: str, data: bytes, content: dict[str, Any], *,
        bot_id: str | None = None, conversation_id: str | None = None, task_id: str | None = None,
    ) -> File:
        """Keep a file our own code wrote (office/). The same name again is a new version."""
        row = await self._add(user_id, name, mime, len(data), "made", Made(content, bot_id, conversation_id, task_id))
        try:
            await self.storage.write(row.id, row.name, row.mime, data)
        except StorageError as exc:
            logger.error("could not keep a made file: %s", exc)
            await self.delete(user_id, row.id)
            raise FileError(STORAGE_DOWN, 503) from None
        return await self._store.ready(row.id, mime, 1) or row

    async def hold_made(
        self, user_id: str, name: str, mime: str, size: int, content: dict[str, Any], *,
        bot_id: str | None = None, conversation_id: str | None = None,
    ) -> File:
        """A place for a file that is still being made. size = about how large it will be."""
        return await self._add(user_id, name, mime, size, "made", Made(content, bot_id, conversation_id))

    async def fill_made(self, row: File, data: bytes) -> File | None:
        """What hold_made() held the place for. None when it was deleted meanwhile."""
        for tried in range(3):  # it was paid for, so don't lose it to one bad moment
            try:
                await self.storage.write(row.id, row.name, row.mime, data)
                break
            except StorageError as exc:
                logger.error("could not keep a made file: %s", exc)
                if tried == 2:
                    raise FileError(STORAGE_DOWN, 503) from None
                await asyncio.sleep(5)
        return await self._store.ready(row.id, row.mime, 1, len(data))

    async def _check(self, row: File, data: bytes) -> File:
        kind, pages = kind_of(data, row.name), 1
        if is_old_office(data):
            raise FileError(OLD_OFFICE)
        if kind is None or kind in RECORDINGS:
            raise FileError(f"That file isn’t what its name says. {self._can_read}")
        if kind == PDF:
            pages = (await read_pdf(data))["pages"]
            limits = await self._billing.file_limits(row.user_id)
            if pages > limits.pages:
                raise PlanLimitError(f"That PDF has {pages} pages. I can read up to {limits.pages} at a time on your plan.")
        elif kind in OFFICE:
            pages = _pages(await self._read_parts(row, kind, data))
        else:
            await asyncio.to_thread(check_image, data)
        if kind != row.mime:  # a PNG named .jpg, say. Its link has to open it as what it is.
            await self.storage.write(row.id, row.name, kind, data)
        done = await self._store.ready(row.id, kind, pages)
        return done or await self.get(row.user_id, row.id)

    # ---------- recordings ----------

    async def spoken(self, user_id: str, data: bytes, within: float | None = None) -> str:
        """What the user says in a voice message, which isn't kept. Empty when nobody speaks. within = seconds it may take."""
        if self.transcriber is None:
            raise FileError("Listening isn’t set up on this server yet.", 503)

        async def arrive(path: Path) -> None:
            await asyncio.to_thread(path.write_bytes, data)

        try:
            async with asyncio.timeout(within):
                lines = await self._hear(user_id, await self._take_apart(user_id, arrive))
        except TimeoutError:
            raise FileError(CAN_NOT_LISTEN, 503) from None
        return " ".join(" ".join(line.words for line in lines).split())

    async def _check_recording(self, row: File) -> File:
        """Listen to it once, when it arrives. After that it is its words, and a few stills of a video."""
        found = await self._take_apart(row.user_id, lambda path: self.storage.copy_to(row.id, path))
        lines = await self._hear(row.user_id, found)
        about = f"{'Video' if found.video else 'Recording'}, {clock(found.seconds)} long."
        if not found.sound:
            about += " It has no sound."
        elif not lines:
            about += " Nobody was heard speaking in it."
        parts = [Part(0, "", about), *as_parts(lines)]
        await self._store.keep_parts(row.id, parts, _is_long(parts, WHOLE_RECORDING))
        if found.stills:
            sheets = json.dumps([b64encode(s).decode() for s in found.stills]).encode()
            await self.storage.write(_stills_key(row.id), "stills.json", "application/json", sheets)
        done = await self._store.ready(row.id, found.mime, _pages(parts, WHOLE_RECORDING) + len(found.stills))
        return done or await self.get(row.user_id, row.id)

    async def _take_apart(self, user_id: str, arrive: Callable[[Path], Awaitable[None]]) -> Recording:
        """arrive = puts the recording at a path."""
        async with self._listening, on_disk() as folder:
            path = folder / "recording"
            await arrive(path)
            with path.open("rb") as arrived:
                kind = recording_kind(arrived.read(64))
            if kind is None:
                raise FileError(f"That file isn’t what its name says. {self._can_read}")
            most = await self._billing.longest_recording(user_id)
            found = await read_recording(path, kind, most * 60)
        if found is None:
            more = (await self._billing.file_limits(user_id)).more
            raise PlanLimitError(f"That recording is too long. I can listen to up to {most} minutes at a time on your plan.{more}")
        return found

    async def _hear(self, user_id: str, found: Recording) -> list[Line]:
        if not found.sound:
            return []
        ticket = await self._billing.take_recording(user_id, max(math.ceil(found.seconds / 60), 1))
        try:
            with usage_scope("recording", user_id=user_id):
                return await self._write_down(found.sound)
        except BaseException as exc:
            await self._billing.give_back(ticket)
            if isinstance(exc, HearError):
                raise FileError(CAN_NOT_LISTEN, 503) from None
            raise

    async def _write_down(self, sound: list[tuple[bytes, float]]) -> list[Line]:
        alone = len(sound) == 1  # who is who can't be matched between pieces
        room = asyncio.Semaphore(HEAR_AT_ONCE)

        async def one(piece: bytes, at: float) -> list[Line]:
            async with room:
                lines, usage = await self.transcriber.hear(piece, speakers=alone)
            await record_usage(self.meter, operation="recording", provider=self.transcriber.name, model=self.transcriber.model, usage=usage)
            return [Line(at + line.at, line.speaker if alone else "", line.words) for line in lines]

        try:
            async with asyncio.TaskGroup() as group:  # one that fails stops the rest, so they cost nothing more
                work = [group.create_task(one(*piece)) for piece in sound]
        except BaseExceptionGroup as exc:
            raise exc.exceptions[0] from None
        return [line for done in work for line in done.result()]

    async def _open_recording(self, row: File, question: str) -> OpenFile:
        parts = await self._store.parts(row.id)
        if not parts:  # one that Jarvis made
            return OpenFile(row.name, row.mime, text="(This was made here, and nobody has listened to or watched it.)")
        about, rest, note = parts[0].words, parts[1:], ""
        if _is_long(parts, WHOLE_RECORDING):
            note = LONG_RECORDING
            best = await self._best(row, rest, question)
            rest = fill([1, *best, *(p.n for p in rest)], rest, WHOLE_RECORDING - len(about))
        stills: tuple[bytes, ...] = ()
        if row.mime.startswith("video/"):
            try:
                stills = tuple(b64decode(s) for s in json.loads(await self.storage.read(_stills_key(row.id))))
            except (StorageError, ValueError) as exc:
                logger.warning("a video opens without its stills: %s", exc)
        return OpenFile(row.name, row.mime, text=f"{about}\n\n{written(rest)}".strip(), note=note, stills=stills)

    # ---------- using ----------

    async def get(self, user_id: str, file_id: str) -> File:
        row = await self._store.get(user_id, file_id)
        if row is None:
            raise LookupError("That file isn’t there any more.")
        return row

    async def pick(self, user_id: str, ids: list[str]) -> list[File]:
        """The files to send with a message."""
        rows = [await self.get(user_id, i) for i in dict.fromkeys(ids)]
        if len(rows) > MAX_ATTACHED:
            raise LookupError(f"You can attach up to {MAX_ATTACHED} files at a time.")
        if any(r.mime not in self._readable for r in rows):
            raise LookupError(self._can_read)
        if any(r.status != "ready" for r in rows):
            raise LookupError("A file is still uploading. Try again in a moment.")
        limits = await self._billing.file_limits(user_id)
        if (pages := sum(r.pages for r in rows)) > limits.pages:
            raise PlanLimitError(f"Those files have {pages} pages together. I can read up to {limits.pages} at a time on your plan.")
        return rows

    async def attach(self, user_id: str, rows: list[File], conversation_id: str, bot_id: str | None) -> None:
        if rows:
            await self._store.attach(user_id, [r.id for r in rows], conversation_id, bot_id)

    async def open_for(self, user_id: str | None, messages: list[dict[str, Any]], *, pdfs: bool, question: str = "") -> dict[str, OpenFile]:
        """Open what these messages name, newest first, as far as one request may hold.

        pdfs = the model opens PDFs itself. Otherwise it gets their text. question = what to look for in long ones, if not the last message.
        """
        question = question or next((str(m.get("content") or "") for m in reversed(messages) if m.get("role") == "user" and not m.get("from_bot")), "")
        wanted = [ref for m in reversed(messages) for ref in m.get("files") or ()]
        if not wanted or not user_id:
            return {}
        pages, room = (await self._billing.file_limits(user_id)).pages, SENT_BYTES
        found: dict[str, OpenFile] = {}
        for file_id in dict.fromkeys(ref["id"] for ref in wanted):
            row = await self._store.get(user_id, file_id)
            if row is None or row.status != "ready" or row.pages > pages:
                continue
            try:
                async with self._looking:
                    file = await (
                        self._open_recording(row, question) if row.mime in RECORDINGS
                        else self._open_office(row, question) if row.mime in OFFICE else self._open(row, pdfs, room)
                    )
            except (FileError, StorageError) as exc:
                logger.warning("could not open file %s: %s", row.id, exc)
                continue
            if file.size <= room:
                found[row.id] = file
                pages -= row.pages
                room -= file.size
        return found

    async def _open(self, row: File, pdfs: bool, room: int) -> OpenFile:
        data = await self.storage.read(row.id)
        if row.mime != PDF:
            data, mime = await asyncio.to_thread(shrink, data, row.mime)
            return OpenFile(row.name, mime, data)
        # Providers refuse a PDF with any protection on it, even one that opens without a password.
        if pdfs and len(data) <= room and b"/Encrypt" not in data:
            return OpenFile(row.name, PDF, data)
        text = (await read_pdf(data, TEXT_CHARS))["text"]
        return OpenFile(row.name, PDF, text=text or "(No text was found. It may be a scan, which this model can’t read.)")

    async def tell(self, row: File, question: str, *, pdfs: bool) -> OpenFile:
        """What a file says about something, as text a tool can return. A picture or a scan has none, so it comes as data."""
        try:
            async with self._looking:
                if row.mime in RECORDINGS:
                    return await self._open_recording(row, question)
                if row.mime in OFFICE:
                    return await self._open_office(row, question)
                if row.mime != PDF:
                    return await self._open(row, pdfs, SENT_BYTES)
                text = (await read_pdf(await self.storage.read(row.id), TEXT_CHARS))["text"]
                if len(_PAGE.sub("", text)) < SCAN_CHARS * row.pages:
                    return await self._open(row, pdfs, SENT_BYTES)
        except StorageError as exc:
            logger.error("could not read a file: %s", exc)
            raise FileError(STORAGE_DOWN, 503) from None
        if len(text) <= WHOLE_CHARS:
            return OpenFile(row.name, PDF, text=text)
        pieces = [text[at : at + PAGE_CHARS] for at in range(0, len(text), PAGE_CHARS)]
        parts = [Part(n, "", piece) for n, piece in enumerate(pieces, 1)]
        best = (await asyncio.to_thread(by_words, question, parts))[:12]
        return OpenFile(row.name, PDF, text=written(fill([1, *best, 2, 3], parts, WHOLE_CHARS)), note=LONG_PDF)

    async def opened_in(self, user_id: str, task_id: str, question: str) -> str:
        """The words of the files a task opened in emails, for its later steps. Pictures have none."""
        rows = [f for f in await self._store.list(user_id) if f.task_id == task_id and f.source == "email" and f.mime not in IMAGES]
        told, room = [], WHOLE_CHARS
        for row in rows[:MAX_ATTACHED]:
            try:
                file = await self.tell(row, question, pdfs=True)
            except FileError as exc:
                logger.warning("could not open file %s for a step: %s", row.id, exc)
                continue
            if file.text and len(file.text) <= room:
                room -= len(file.text)
                told.append(f"“{row.name}”:\n{file.text}" + (f"\n({file.note})" if file.note else ""))
        return "\n\n".join(told)

    async def _for_bot(self, user_id: str, bot_id: str | None, conversation_id: str | None = None) -> list[File]:
        """What this bot may use, newest first: its own, the ones in the skills it can use, and all in the chat it is in, which may be a group."""
        also = await self.skills.file_ids(user_id, bot_id) if self.skills is not None else set()
        return [f for f in await self._store.list(user_id) if f.bot_id == bot_id or f.id in also or (conversation_id and f.conversation_id == conversation_id)]

    async def existing(self, user_id: str) -> set[str]:
        return {f.id for f in await self._store.list(user_id)}

    async def keep(self, user_id: str, ids: list[str]) -> None:
        """They are in a skill now."""
        if ids:
            await self._store.keep(user_id, ids)

    async def to_send(self, user_id: str, bot_id: str | None, names: list[str], *, conversation_id: str | None, task_id: str | None) -> list[File]:
        """The files with these names, to send to someone. The name must be the whole name, so that no other file goes out.
        Of several, one from this chat or task comes first, then the newest. Raises LookupError, worded for the model."""
        mine = await self._for_bot(user_id, bot_id, conversation_id)
        here = [f for f in mine if (conversation_id and f.conversation_id == conversation_id) or (task_id and f.task_id == task_id)]
        found: dict[str, File] = {}
        for name in names:
            wanted = name.strip().casefold()
            row = next((f for f in [*here, *mine] if f.name.casefold() == wanted), None)
            if row is None:
                known = ", ".join(f"“{n}”" for n in list(dict.fromkeys(f.name for f in [*here, *mine]))[:20])
                raise LookupError(f"there is no file called “{name}”. {f'There are: {known}.' if known else 'There are no files yet.'}")
            found[row.id] = row
        return list(found.values())

    # ---------- Office files ----------

    async def _read_parts(self, row: File, mime: str, data: bytes) -> list[Part]:
        found = await read_office(data, mime)
        if not any(words.strip() for _, words in found["parts"]):
            raise FileError("I couldn’t find any text in that file.")
        parts = [Part(0, "", found["about"]), *(Part(n, h, w) for n, (h, w) in enumerate(found["parts"], 1))]
        await self._store.keep_parts(row.id, parts, _is_long(parts))
        return parts

    async def _parts(self, row: File) -> list[Part]:
        """Read once, when it arrives. One that Jarvis made is read when it is first needed."""
        return await self._store.parts(row.id) or await self._read_parts(row, row.mime, await self.storage.read(row.id))

    async def _open_office(self, row: File, question: str) -> OpenFile:
        parts = await self._parts(row)
        about, rest = parts[0].words, parts[1:]
        notes = [SUMS] if ", sum " in about else []
        if _is_long(parts):
            notes.append(LONG)
            best = await self._best(row, rest, question)
            rest = fill([1, *best, *(p.n for p in rest[:3])], rest, WHOLE_CHARS - len(about))
        return OpenFile(row.name, row.mime, text=f"{about}\n\n{written(rest)}".strip(), note=" ".join(notes))

    async def _best(self, row: File, parts: list[Part], question: str) -> list[int]:
        near: list[int] = []
        if self._embedder is not None and question.strip():
            try:
                with usage_scope("file_search", user_id=row.user_id):
                    near = await self._store.nearest(row.id, await self._embedder.embed(question), 12)
            except EmbeddingError as exc:
                logger.warning("searching a file by its words only: %s", exc)
        return together(near, (await asyncio.to_thread(by_words, question, parts))[:12])

    async def _named(self, user_id: str, bot_id: str | None, name: str, kinds: tuple[str, ...], words: str, conversation_id: str | None) -> File:
        """The newest one with this name. Raises LookupError, worded for the model."""
        def fits(f: File) -> bool:
            return "recording" in kinds and f.source != "made" if f.mime in RECORDINGS else OFFICE.get(f.mime) in kinds

        mine = [f for f in await self._for_bot(user_id, bot_id, conversation_id) if fits(f)]
        wanted = name.strip().casefold()
        row = next((f for f in mine if f.name.casefold() == wanted), None) or next((f for f in mine if wanted and wanted in f.name.casefold()), None)
        if row is None:
            names = ", ".join(f"“{n}”" for n in list(dict.fromkeys(f.name for f in mine))[:20])
            raise LookupError(f"there is no such file. {f'There are: {names}.' if names else f'There are no {words} files.'}")
        return row

    async def add_up(self, user_id: str, bot_id: str | None, name: str, ask: dict[str, str], conversation_id: str | None = None) -> dict:
        """Sums and counts of a sheet, from every row. Raises LookupError, worded for the model."""
        row = await self._named(user_id, bot_id, name, ("xlsx", "csv"), "Excel or CSV", conversation_id)
        async with self._looking:
            return await add_up(await self.storage.read(row.id), row.mime, ask)

    async def search(self, user_id: str, bot_id: str | None, name: str, question: str, conversation_id: str | None = None) -> str:
        """What a file says about something, for the model. Raises LookupError, worded for it."""
        row = await self._named(user_id, bot_id, name, (*OFFICE.values(), "recording"), "Word, Excel, PowerPoint, CSV or recorded", conversation_id)
        async with self._looking:
            parts = await (self._store.parts(row.id) if row.mime in RECORDINGS else self._parts(row))
        found = fill(await self._best(row, parts[1:], question), parts[1:], WHOLE_CHARS // 2)
        return written(found)

    async def embed_parts(self) -> None:
        """Called often by the job worker: make the next few embeddings of long files."""
        if self._embedder is None or time.monotonic() < self._embed_after:
            return
        rows = await self._store.without_embedding(EMBED_AT_ONCE)
        if not rows:
            return
        user_id = rows[0][0]  # one person at a time, so the cost is noted for the right one
        rows = [r for r in rows if r[0] == user_id]
        try:
            with usage_scope("file_embed", user_id=user_id):
                vectors = await self._embedder.embed_many([part.text for _, _, part in rows])
        except EmbeddingError as exc:
            self._embed_after = time.monotonic() + EMBED_AGAIN_SECONDS
            logger.warning("will make a file’s embeddings later: %s", exc)
            return
        await self._store.keep_embeddings([(file_id, part.n, v) for (_, file_id, part), v in zip(rows, vectors, strict=True)])

    # ---------- the Files screen ----------

    async def overview(self, user_id: str) -> dict:
        limits = await self._billing.file_limits(user_id)
        return {
            "on": True, "recordings": self.transcriber is not None, "largest": limits.largest, "space": limits.space, "used": await self._store.used(user_id),
            "files": await self._store.list(user_id),
        }

    async def pin(self, user_id: str, file_id: str, pinned: bool) -> File:
        row = await self._store.pin(user_id, file_id, pinned)
        if row is None:
            raise LookupError("That file isn’t there any more.")
        return row

    async def link(self, user_id: str, file_id: str) -> str:
        row = await self.get(user_id, file_id)
        if row.status != "ready":
            raise FileError("That file isn’t ready yet. Try again in a minute.", 409)
        return self.storage.link(row.id)

    async def read(self, user_id: str, file_id: str) -> tuple[File, bytes]:
        row = await self.get(user_id, file_id)
        try:
            return row, await self.storage.read(row.id)
        except StorageError as exc:
            logger.error("could not read a file: %s", exc)
            raise FileError(STORAGE_DOWN, 503) from None

    async def made_by(self, user_id: str, bot_id: str | None) -> list[File]:
        """What one bot made, newest first."""
        return [f for f in await self._store.list(user_id) if f.source == "made" and f.bot_id == bot_id]

    async def content(self, user_id: str, file_id: str) -> dict[str, Any] | None:
        """What a made file was made from."""
        return await self._store.content(user_id, file_id)

    async def for_tasks(self, user_id: str, task_ids: list[str]) -> dict[str, list[dict]]:
        """What these tasks made, by task, as a message names it. Only the latest of each name."""
        found: dict[str, dict[str, dict]] = {}
        for row in await self._store.for_tasks(user_id, task_ids):
            found.setdefault(row.task_id, {})[row.name] = row.ref
        return {task: list(files.values()) for task, files in found.items()}

    async def delete(self, user_id: str, file_id: str) -> None:
        if not await self._store.hide(user_id, file_id):
            return
        try:  # sweep() does it again later, in case this fails or an upload is still arriving
            await self._erase(file_id)
        except StorageError as exc:
            logger.warning("will delete a file later: %s", exc)

    async def _erase(self, file_id: str) -> None:
        await self.storage.delete(file_id)
        await self.storage.delete(_stills_key(file_id))

    async def hide_for_bot(self, user_id: str, bot_id: str) -> None:
        """Its files go with it, except the ones in a skill that stays. sweep() empties the storage."""
        stay = await self.skills.file_ids(user_id) if self.skills is not None else set()
        await self._store.hide_for_bot(user_id, bot_id, stay)

    async def sweep(self) -> None:
        """Called often by the job worker; works every few minutes."""
        if time.monotonic() - self._swept < SWEEP_SECONDS:
            return
        self._swept = time.monotonic()
        for file_id in await self._store.leftovers():
            try:
                await self._erase(file_id)
            except StorageError as exc:
                logger.warning("could not delete a file yet: %s", exc)
                return
            await self._store.forget(file_id)

    async def aclose(self) -> None:
        for made_with in (self.images, self.videos, self.transcriber):
            if made_with is not None:
                await made_with.aclose()
        await self.storage.aclose()
