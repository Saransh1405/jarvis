"""Make a picture within the user's plan, and keep it with their files."""

import re

from jarvis_ai.files.look import kind_of, size_of
from jarvis_ai.files.store import File
from jarvis_ai.images.providers import ImageError
from jarvis_ai.llm.usage import usage_scope
from jarvis_ai.observability.usage_meter import record_usage

SHAPES = {"square": "1:1", "portrait": "3:4", "landscape": "4:3", "wide": "16:9", "tall": "9:16"}
MOST_PICTURES = 5  # to start from
MOST_WORDS = 4000
ABOUT_SIZE = 2_000_000  # of one picture, in bytes
_ENDING = {"image/png": "png", "image/jpeg": "jpg", "image/webp": "webp"}
NONE_MADE = (
    "no image was made, and it didn’t count toward the user’s limit. The image service may not allow this one. "
    "Tell the user, and offer to try it described another way."
)


def clean_name(name: str) -> str:
    """Without an ending. Empty when nothing is left."""
    name = re.sub(r'[\\/:*?"<>|\x00-\x1f]', " ", name)
    return " ".join(re.sub(r"\.(?:png|jpe?g|webp|gif)$", "", name.strip(), flags=re.IGNORECASE).split())[:80].strip(" .")


class Images:
    def __init__(self, provider, files, billing, meter=None) -> None:
        self._provider = provider
        self._files = files
        self._billing = billing
        self._meter = meter

    async def make(
        self, user_id: str, name: str, words: str, shape: str | None, start_from: list[str], *,
        bot_id: str | None = None, conversation_id: str | None = None, task_id: str | None = None,
    ) -> File:
        """start_from = names of pictures in the user's files. The same name again is a new version.

        Raises ImageError, FileError, LookupError or PlanLimitError. The first and third are worded for the model.
        """
        name, words = clean_name(name), words.strip()
        if not name:
            raise ImageError("give the image a short name.")
        if not words or len(words) > MOST_WORDS:
            raise ImageError(f"describe the image, in up to {MOST_WORDS} characters.")
        if len(start_from) > MOST_PICTURES:
            raise ImageError(f"an image can start from up to {MOST_PICTURES} others.")
        rows = await self._files.to_send(user_id, bot_id, start_from, conversation_id=conversation_id, task_id=task_id)
        if other := next((r for r in rows if not r.mime.startswith("image/")), None):
            raise ImageError(f"“{other.name}” is not an image.")
        await self._files.check_room(user_id, ABOUT_SIZE)  # before it costs anything
        pictures = [await self._files.tell(r, "", pdfs=False) for r in rows]
        ratio = SHAPES.get(shape or "") or (_nearest(pictures[0].data) if pictures else "1:1")

        ticket, file = await self._billing.take_image(user_id), None
        try:
            with usage_scope("image", user_id=user_id):
                answer = await self._provider.make(words, ratio, pictures)
                await record_usage(self._meter, operation="image", provider=self._provider.name, model=self._provider.model, usage=answer.usage)
            mime = kind_of(answer.data) if answer.data else None
            if mime not in _ENDING:
                raise ImageError(NONE_MADE)
            content = {"description": words, "shape": ratio, "made_from": [r.name for r in rows]}
            file = await self._files.keep_made(
                user_id, f"{name}.{_ENDING[mime]}", mime, answer.data, content, bot_id=bot_id, conversation_id=conversation_id, task_id=task_id,
            )
            return file
        finally:  # also when the user closed the chat meanwhile
            if file is None:
                await self._billing.give_back(ticket)

    async def aclose(self) -> None:
        await self._provider.aclose()


def _nearest(data: bytes) -> str:
    """The shape closest to a picture's own, so that a change keeps it."""
    width, height = size_of(data)

    def far(ratio: str) -> float:
        w, h = map(int, ratio.split(":"))
        return max(width * h / (height * w), height * w / (width * h))

    return min(("1:1", "2:3", "3:2", "3:4", "4:3", "4:5", "5:4", "9:16", "16:9", "21:9"), key=far)
