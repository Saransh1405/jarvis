"""Who makes the videos. To add a company, write a class with a name, a model and this make()."""

import asyncio
import logging
import re
from base64 import b64decode
from collections.abc import Awaitable, Callable
from dataclasses import dataclass

import httpx

from jarvis_ai.llm.files import OpenFile
from jarvis_ai.llm.usage import TokenUsage

logger = logging.getLogger(__name__)

SECONDS = 420  # most take one to three minutes
READY_SECONDS = 180  # until a finished one can be downloaded
MOST_BYTES = 100_000_000
_FILE = re.compile(r"files/([A-Za-z0-9_-]+)")


class VideoError(Exception):
    """No video was made. Worded for the model, which tells the user. again = nothing was paid, and waiting may help."""

    def __init__(self, message: str, *, again: bool = False) -> None:
        super().__init__(message)
        self.again = again


BUSY = "the video service is busy. Ask the user to try again in a few minutes."
REFUSED = "the video service refused the request, so videos can’t be made right now. Tell the user, and don’t try again."
LOST = "the video service didn’t send the video. Ask the user to try again in a few minutes."


@dataclass(frozen=True)
class Answer:
    """data = the video, or None when the company made none. The call may cost something either way."""

    data: bytes | None
    usage: TokenUsage | None


class GeminiVideos:
    """https://ai.google.dev/gemini-api/docs/omni"""

    name = "gemini"

    def __init__(self, api_key: str, model: str, *, transport=None, wait: float = 5) -> None:
        self.model = model
        self._wait = wait
        self._transport = transport
        self._http = httpx.AsyncClient(
            base_url="https://generativelanguage.googleapis.com", timeout=httpx.Timeout(10, read=SECONDS, write=120), transport=transport,
            headers={"x-goog-api-key": api_key, "Api-Revision": "2026-05-20"},
        )

    async def make(
        self, words: str, shape: str, seconds: int, start_from: list[OpenFile], *, paid: Callable[[TokenUsage | None], Awaitable[None]] | None = None,
    ) -> Answer:
        """start_from = pictures, or one video to change, which keeps its own shape and length. paid = called as soon as the cost is known."""
        changing = any(f.mime.startswith("video/") for f in start_from)
        body = {
            "model": self.model,
            "input": [
                *({"type": f.mime.partition("/")[0], "mime_type": f.mime, "data": f.base64} for f in start_from), {"type": "text", "text": words},
            ],
            # A link, because a video is too large for an answer. That needs store, so all of it is deleted below.
            "response_format": {"type": "video", "delivery": "uri"}
            | ({} if changing else {"aspect_ratio": shape, "resolution": "720p", "duration": f"{seconds}s"}),
            "store": True,
        }
        if changing:
            body["generation_config"] = {"video_config": {"task": "edit"}}
        try:
            res = await self._http.post("/v1beta/interactions", json=body)
        except httpx.HTTPError as exc:
            logger.warning("no answer from gemini videos: %s", type(exc).__name__)
            # Once it has the request, it may be making the video, and asking again would pay twice.
            raise VideoError(BUSY, again=isinstance(exc, (httpx.ConnectError, httpx.ConnectTimeout))) from None
        if res.status_code != 200:
            raise self._problem(res)
        found = res.json()
        usage = _usage(found)
        if paid is not None:
            await paid(usage)
        made = [
            part for step in found.get("steps") or [] if step.get("type") == "model_output"
            for part in step.get("content") or [] if part.get("type") == "video" and (part.get("data") or part.get("uri"))
        ]
        kept = _FILE.search(str(made[-1].get("uri") or "")) if made else None
        try:
            if not made:
                logger.info("gemini made no video: status=%s", found.get("status"))
                return Answer(None, usage)
            if made[-1].get("data"):
                return Answer(b64decode(made[-1]["data"]), usage)
            if kept is None:
                raise VideoError(LOST)
            return Answer(await self._fetch(kept[1]), usage)
        finally:
            await asyncio.shield(self._forget(found.get("id"), kept[1] if kept else None))

    async def _fetch(self, file_id: str) -> bytes:
        problems = 0
        for _ in range(int(READY_SECONDS / max(self._wait, 0.01))):
            try:
                res = await self._http.get(f"/v1beta/files/{file_id}", timeout=30)
                state = res.json().get("state") if res.status_code == 200 else None
                if state == "FAILED":
                    logger.error("gemini could not finish a video")
                    raise VideoError(LOST)
                if state == "ACTIVE":
                    return await self._download(f"/v1beta/files/{file_id}:download?alt=media")
                problems += res.status_code != 200
            except (httpx.HTTPError, ValueError) as exc:
                logger.warning("could not get a video yet: %s", type(exc).__name__)
                problems += 1
            if problems >= 5:
                break
            await asyncio.sleep(self._wait)
        logger.error("a video was made but could not be downloaded")
        raise VideoError(LOST)

    async def _download(self, url: str) -> bytes:
        res = await self._get(self._http, url)
        if isinstance(res, str):  # sent on to another address, which must not get our key
            async with httpx.AsyncClient(timeout=60, transport=self._transport) as plain:
                res = await self._get(plain, res)
        if isinstance(res, str):
            raise httpx.TooManyRedirects("more than one")
        return res

    @staticmethod
    async def _get(client: httpx.AsyncClient, url: str) -> bytes | str:
        async with client.stream("GET", url, timeout=60) as res:
            if res.has_redirect_location:
                return str(res.url.join(res.headers["location"]))
            res.raise_for_status()
            data = bytearray()
            async for some in res.aiter_bytes():
                data += some
                if len(data) > MOST_BYTES:
                    logger.error("a made video is larger than %s bytes", MOST_BYTES)
                    raise VideoError(LOST)
            return bytes(data)

    async def _forget(self, interaction_id: str | None, file_id: str | None) -> None:
        """Google would otherwise keep them for days or weeks."""
        for path in (file_id and f"/v1beta/files/{file_id}", interaction_id and f"/v1beta/interactions/{interaction_id}"):
            if path:
                try:
                    res = await self._http.delete(path, timeout=20)
                    if res.status_code >= 400 and res.status_code != 404:
                        logger.warning("google kept part of a video: %s", res.status_code)
                except httpx.HTTPError as exc:
                    logger.warning("google may have kept part of a video: %s", type(exc).__name__)

    @staticmethod
    def _problem(res: httpx.Response) -> VideoError:
        try:
            error = res.json()["error"]
            why = f"{error.get('status') or error.get('code')}: {str(error.get('message'))[:300]}"
        except (ValueError, KeyError, TypeError, AttributeError):
            why = "no reason given"
        logger.error("gemini videos answered %s %s", res.status_code, why)
        no_billing = "free tier" in why.lower() or "limit: 0" in why.lower()  # Google allows no videos there, so waiting won't help
        if (res.status_code == 429 and not no_billing) or res.status_code >= 500:
            return VideoError(BUSY, again=True)
        return VideoError(REFUSED)

    async def aclose(self) -> None:
        await self._http.aclose()


def _usage(found: dict) -> TokenUsage | None:
    used = found.get("usage") or {}
    by_kind = {t.get("modality"): t.get("tokens") or 0 for t in used.get("output_tokens_by_modality") or []}
    return TokenUsage(
        input_tokens=used.get("total_input_tokens") or 0,
        output_tokens=(used.get("total_output_tokens") or 0) + (used.get("total_thought_tokens") or 0),
        cached_tokens=used.get("total_cached_tokens") or 0,
        image_tokens=by_kind.get("video", 0),
    ) if used else None
