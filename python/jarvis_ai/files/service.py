"""Keep, open and delete the files a user attaches and the ones Jarvis makes, within their plan."""

import asyncio
import logging
import math
import re
import time
from typing import Any

from jarvis_ai.billing.plans import PlanLimitError
from jarvis_ai.files.look import IMAGES, OFFICE, OLD_OFFICE, PDF, READABLE, TEXT_CHARS, FileError, add_up, check_image, is_old_office, kind_of, read_office, read_pdf, shrink
from jarvis_ai.files.storage import StorageError
from jarvis_ai.files.store import File, Made, Part
from jarvis_ai.llm.files import OpenFile
from jarvis_ai.llm.usage import usage_scope
from jarvis_ai.memory.embeddings import EmbeddingError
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
NOT_READABLE = "I can read PDFs, Word, Excel, PowerPoint and CSV files, and PNG, JPEG, WebP and GIF images."
SUMS = "The sums were worked out by code from every row, so use them and never add rows up yourself. For a sum for each group, such as each region, use add_up_sheet."
LONG = (
    "It is long, so you only see what is in it and the parts that best match the question. Use search_file to look for more before you "
    "say that something isn’t there. Never count or add up from the parts you see: use add_up_sheet, which reads every row."
)
LONG_PDF = (
    "It is long, so you only see the start and the parts that best match the question. Ask again with other words before you say "
    "that something isn’t there, and never count or add up from these parts."
)
SCAN_CHARS = 60  # a page with less text than this is a picture of a page
_PAGE = re.compile(r"\[Page \d+\]\s*")
STORAGE_DOWN = "Files aren’t working right now. Try again in a minute."


def size_words(size: int) -> str:
    return f"{size / 1000 / MB:g} GB" if size >= 1000 * MB else f"{size / MB:.1f} MB".replace(".0 ", " ")


def _clean(name: str) -> str:
    return " ".join("".join(c for c in name if c.isprintable()).split())[:MAX_NAME] or "File"


def _is_long(parts: list[Part]) -> bool:
    return sum(len(p.text) for p in parts) > WHOLE_CHARS


def _pages(parts: list[Part]) -> int:
    """What it takes up in one request. Never more than its whole length or what a long one is cut to."""
    return max(1, math.ceil(min(sum(len(p.text) for p in parts), WHOLE_CHARS) / PAGE_CHARS))


class Files:
    def __init__(self, store, storage, billing, embedder=None) -> None:
        self._store = store
        self.storage = storage
        self._billing = billing
        self._embedder = embedder
        self.images = None  # set by build_images when making pictures is set up
        self._embed_after = -float(EMBED_AGAIN_SECONDS)
        self._looking = asyncio.Semaphore(2)  # whole files are in memory while they are looked at
        self._swept = -float(SWEEP_SECONDS)

    # ---------- adding ----------

    async def _add(self, user_id: str, name: str, mime: str, size: int, source: str, made: Made | None = None) -> File:
        name = _clean(name)
        if source != "made" and mime not in READABLE:
            raise FileError(f"I can’t read that kind of file yet. {NOT_READABLE}")
        if size < 1:
            raise FileError("That file is empty.")
        limits = await self._billing.file_limits(user_id)
        more = "" if limits.plan.id == "pro" else " You can change plan in Settings, Plans."
        if size > limits.largest:
            raise PlanLimitError(f"Files can be up to {size_words(limits.largest)} on the {limits.plan.name} plan.{more}")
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
        more = "" if limits.plan.id == "pro" else " You can change plan in Settings, Plans."
        return PlanLimitError(f"That doesn’t fit in your {size_words(limits.space)} of space. Delete some in Files.{more}")

    async def start(self, user_id: str, name: str, mime: str, size: int) -> dict:
        """Hold a place for a file, and say where the browser can send it."""
        row = await self._add(user_id, name, mime, size, "upload")
        return {"id": row.id, "upload": self.storage.upload_link(row.id, row.name, row.mime, row.size)}

    async def finish(self, user_id: str, file_id: str) -> File:
        """The browser says it has sent the file. Look at what really arrived."""
        row = await self.get(user_id, file_id)
        if row.status == "ready":
            return row
        try:
            size = await self.storage.size(row.id)
            if size is None:
                raise FileError("The upload didn’t finish. Try again.", 409)
            if size != row.size:
                raise FileError("The upload was damaged on the way. Try again.")
            async with self._looking:
                return await self._check(row, await self.storage.read(row.id))
        except (FileError, PlanLimitError) as exc:
            if getattr(exc, "status_code", None) != 409:
                await self.delete(user_id, row.id)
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
            async with self._looking:
                await self.storage.write(row.id, row.name, row.mime, data)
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

    async def _check(self, row: File, data: bytes) -> File:
        kind, pages = kind_of(data, row.name), 1
        if is_old_office(data):
            raise FileError(OLD_OFFICE)
        if kind is None:
            raise FileError(f"That file isn’t what its name says. {NOT_READABLE}")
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
        if any(r.mime not in READABLE for r in rows):
            raise LookupError(NOT_READABLE)
        if any(r.status != "ready" for r in rows):
            raise LookupError("A file is still uploading. Try again in a moment.")
        limits = await self._billing.file_limits(user_id)
        if (pages := sum(r.pages for r in rows)) > limits.pages:
            raise PlanLimitError(f"Those files have {pages} pages together. I can read up to {limits.pages} at a time on your plan.")
        return rows

    async def attach(self, user_id: str, rows: list[File], conversation_id: str, bot_id: str | None) -> None:
        if rows:
            await self._store.attach(user_id, [r.id for r in rows], conversation_id, bot_id)

    async def open_for(self, user_id: str | None, messages: list[dict[str, Any]], *, pdfs: bool) -> dict[str, OpenFile]:
        """Open what these messages name, newest first, as far as one request may hold.

        pdfs = the model opens PDFs itself. Otherwise it gets their text.
        """
        question = next((str(m.get("content") or "") for m in reversed(messages) if m.get("role") == "user"), "")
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
                    file = await (self._open_office(row, question) if row.mime in OFFICE else self._open(row, pdfs, room))
            except (FileError, StorageError) as exc:
                logger.warning("could not open file %s: %s", row.id, exc)
                continue
            if len(file.data) <= room:
                found[row.id] = file
                pages -= row.pages
                room -= len(file.data)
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

    async def to_send(self, user_id: str, bot_id: str | None, names: list[str], *, conversation_id: str | None, task_id: str | None) -> list[File]:
        """The files with these names, to send to someone. The name must be the whole name, so that no other file goes out.
        Of several, one from this chat or task comes first, then the newest. Raises LookupError, worded for the model."""
        mine = [f for f in await self._store.list(user_id) if f.bot_id == bot_id]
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

    async def _named(self, user_id: str, bot_id: str | None, name: str, kinds: tuple[str, ...], words: str) -> File:
        """The newest one with this name. Raises LookupError, worded for the model."""
        mine = [f for f in await self._store.list(user_id) if f.bot_id == bot_id and OFFICE.get(f.mime) in kinds]
        wanted = name.strip().casefold()
        row = next((f for f in mine if f.name.casefold() == wanted), None) or next((f for f in mine if wanted and wanted in f.name.casefold()), None)
        if row is None:
            names = ", ".join(f"“{n}”" for n in list(dict.fromkeys(f.name for f in mine))[:20])
            raise LookupError(f"there is no such file. {f'There are: {names}.' if names else f'There are no {words} files.'}")
        return row

    async def add_up(self, user_id: str, bot_id: str | None, name: str, ask: dict[str, str]) -> dict:
        """Sums and counts of a sheet, from every row. Raises LookupError, worded for the model."""
        row = await self._named(user_id, bot_id, name, ("xlsx", "csv"), "Excel or CSV")
        async with self._looking:
            return await add_up(await self.storage.read(row.id), row.mime, ask)

    async def search(self, user_id: str, bot_id: str | None, name: str, question: str) -> str:
        """What a file says about something, for the model. Raises LookupError, worded for it."""
        row = await self._named(user_id, bot_id, name, tuple(OFFICE.values()), "Word, Excel, PowerPoint or CSV")
        async with self._looking:
            parts = await self._parts(row)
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
            "on": True, "largest": limits.largest, "space": limits.space, "used": await self._store.used(user_id),
            "files": await self._store.list(user_id),
        }

    async def pin(self, user_id: str, file_id: str, pinned: bool) -> File:
        row = await self._store.pin(user_id, file_id, pinned)
        if row is None:
            raise LookupError("That file isn’t there any more.")
        return row

    async def link(self, user_id: str, file_id: str) -> str:
        row = await self.get(user_id, file_id)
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
            await self.storage.delete(file_id)
        except StorageError as exc:
            logger.warning("will delete a file later: %s", exc)

    async def hide_for_bot(self, user_id: str, bot_id: str) -> None:
        """Its files go with it. sweep() empties the storage."""
        await self._store.hide_for_bot(user_id, bot_id)

    async def sweep(self) -> None:
        """Called often by the job worker; works every few minutes."""
        if time.monotonic() - self._swept < SWEEP_SECONDS:
            return
        self._swept = time.monotonic()
        for file_id in await self._store.leftovers():
            try:
                await self.storage.delete(file_id)
            except StorageError as exc:
                logger.warning("could not delete a file yet: %s", exc)
                return
            await self._store.forget(file_id)

    async def aclose(self) -> None:
        if self.images is not None:
            await self.images.aclose()
        await self.storage.aclose()
