"""Who makes the pictures. To add a company, write a class with a name, a model and this make()."""

import logging
from base64 import b64decode
from dataclasses import dataclass

import httpx

from jarvis_ai.llm.files import OpenFile
from jarvis_ai.llm.usage import TokenUsage

logger = logging.getLogger(__name__)

SECONDS = 100  # most take 10 to 30


class ImageError(Exception):
    """No picture was made. Worded for the model, which tells the user."""


@dataclass(frozen=True)
class Answer:
    """data = the picture, or None when the company made none. The call may cost something either way."""

    data: bytes | None
    usage: TokenUsage | None


class GeminiImages:
    """https://ai.google.dev/gemini-api/docs/image-generation"""

    name = "gemini"

    def __init__(self, api_key: str, model: str, *, transport=None) -> None:
        self.model = model
        self._http = httpx.AsyncClient(
            base_url="https://generativelanguage.googleapis.com", timeout=httpx.Timeout(10, read=SECONDS, write=60), transport=transport,
            headers={"x-goog-api-key": api_key, "Api-Revision": "2026-05-20"},
        )

    async def make(self, words: str, shape: str, pictures: list[OpenFile]) -> Answer:
        """shape = width:height. pictures = what to start from."""
        body = {
            "model": self.model,
            "input": [{"type": "text", "text": words}, *({"type": "image", "mime_type": p.mime, "data": p.base64} for p in pictures)],
            "response_format": {"type": "image", "mime_type": "image/png", "aspect_ratio": shape, "image_size": "1K"},
            "store": False,  # Google would otherwise keep the words and pictures for weeks
        }
        try:
            res = await self._http.post("/v1beta/interactions", json=body)
        except httpx.HTTPError as exc:
            logger.warning("no answer from gemini images: %s", type(exc).__name__)
            raise ImageError("the image service didn’t answer. Ask the user to try again in a minute.") from None
        if res.status_code != 200:
            raise self._problem(res)
        found = res.json()
        used = found.get("usage") or {}
        by_kind = {t.get("modality"): t.get("tokens") or 0 for t in used.get("output_tokens_by_modality") or []}
        usage = TokenUsage(
            input_tokens=used.get("total_input_tokens") or 0,
            output_tokens=(used.get("total_output_tokens") or 0) + (used.get("total_thought_tokens") or 0),
            cached_tokens=used.get("total_cached_tokens") or 0,
            image_tokens=by_kind.get("image", 0),
        ) if used else None
        made = [
            part["data"] for step in found.get("steps") or [] if step.get("type") == "model_output"
            for part in step.get("content") or [] if part.get("type") == "image" and part.get("data")
        ]
        if not made:
            logger.info("gemini made no image: status=%s", found.get("status"))
        return Answer(b64decode(made[-1]) if made else None, usage)

    @staticmethod
    def _problem(res: httpx.Response) -> ImageError:
        try:
            error = res.json()["error"]
            why = f"{error.get('status') or error.get('code')}: {str(error.get('message'))[:300]}"
        except (ValueError, KeyError, TypeError, AttributeError):
            why = "no reason given"
        logger.error("gemini images answered %s %s", res.status_code, why)
        no_billing = "free tier" in why.lower()  # Google allows no images there, so waiting won't help
        if (res.status_code == 429 and not no_billing) or res.status_code >= 500:
            return ImageError("the image service is busy. Ask the user to try again in a few minutes.")
        return ImageError("the image service refused the request, so images can’t be made right now. Tell the user, and don’t try again.")

    async def aclose(self) -> None:
        await self._http.aclose()
