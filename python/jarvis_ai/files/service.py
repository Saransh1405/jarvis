"""Keep, open and delete the files a user attaches and the ones Jarvis makes, within their plan."""

import asyncio
import logging
import time
from typing import Any

from jarvis_ai.billing.plans import PlanLimitError
from jarvis_ai.files.look import IMAGES, PDF, TEXT_CHARS, FileError, check_image, kind_of, read_pdf, shrink
from jarvis_ai.files.storage import StorageError
from jarvis_ai.files.store import File, Made
from jarvis_ai.llm.files import OpenFile

logger = logging.getLogger(__name__)

MB = 1_000_000
MAX_ATTACHED = 5  # in one message
MAX_NAME = 200
SENT_BYTES = 20 * MB  # of files in one request to a model; bigger PDFs go as text
SWEEP_SECONDS = 300
NOT_READABLE = "I can read PDFs and PNG, JPEG, WebP and GIF images."
STORAGE_DOWN = "Files aren’t working right now. Try again in a minute."


def size_words(size: int) -> str:
    return f"{size / 1000 / MB:g} GB" if size >= 1000 * MB else f"{size / MB:.1f} MB".replace(".0 ", " ")


class Files:
    def __init__(self, store, storage, billing) -> None:
        self._store = store
        self.storage = storage
        self._billing = billing
        self._looking = asyncio.Semaphore(2)  # whole files are in memory while they are looked at
        self._swept = -float(SWEEP_SECONDS)

    # ---------- adding ----------

    async def _add(self, user_id: str, name: str, mime: str, size: int, source: str, made: Made | None = None) -> File:
        name = " ".join("".join(c for c in name if c.isprintable()).split())[:MAX_NAME] or "File"
        if made is None and mime not in IMAGES and mime != PDF:
            raise FileError(f"I can’t read that kind of file yet. {NOT_READABLE}")
        if size < 1:
            raise FileError("That file is empty.")
        limits = await self._billing.file_limits(user_id)
        more = "" if limits.plan.id == "pro" else " You can change plan in Settings, Plans."
        if size > limits.largest:
            raise PlanLimitError(f"Files can be up to {size_words(limits.largest)} on the {limits.plan.name} plan.{more}")
        row = await self._store.add(user_id, name, mime, size, source, limits.space, made)
        if row is None:
            raise PlanLimitError(f"That doesn’t fit in your {size_words(limits.space)} of space. Delete some in Files.{more}")
        return row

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

    async def save(self, user_id: str, name: str, data: bytes, source: str) -> File:
        """Keep a file that is already here, such as one from Telegram."""
        row = await self._add(user_id, name, kind_of(data) or "", len(data), source)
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
        kind, pages = kind_of(data), 1
        if kind is None:
            raise FileError(f"That file isn’t what its name says. {NOT_READABLE}")
        if kind == PDF:
            pages = (await read_pdf(data))["pages"]
            limits = await self._billing.file_limits(row.user_id)
            if pages > limits.pages:
                raise PlanLimitError(f"That PDF has {pages} pages. I can read up to {limits.pages} at a time on your plan.")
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
        if any(r.mime != PDF and r.mime not in IMAGES for r in rows):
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
                    file = await self._open(row, pdfs, room)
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

    # ---------- the Files screen ----------

    async def overview(self, user_id: str) -> dict:
        limits = await self._billing.file_limits(user_id)
        return {
            "on": True, "largest": limits.largest, "space": limits.space, "used": await self._store.used(user_id),
            "files": await self._store.list(user_id),
        }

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
        await self.storage.aclose()
