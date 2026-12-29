"""Who writes down what is said in a recording. To add a company, write a class with a name, a model and this hear()."""

import asyncio
import logging
from base64 import b64encode
from dataclasses import dataclass

import httpx

from jarvis_ai.files.store import Part
from jarvis_ai.llm.usage import TokenUsage

logger = logging.getLogger(__name__)

SECONDS = 240  # a piece of 15 minutes takes well under one
TRIES = 3
LINE_SECONDS = 20  # a line ends with the first sentence after this
LONGEST_LINE = 40
PART_SECONDS = 60


class HearError(Exception):
    """It couldn't be listened to."""


@dataclass(frozen=True)
class Line:
    at: float  # seconds from the start of the recording
    speaker: str
    words: str


def clock(seconds: float) -> str:
    whole = int(seconds)
    hours, minutes = whole // 3600, whole // 60 % 60
    return f"{hours}:{minutes:02}:{whole % 60:02}" if hours else f"{minutes}:{whole % 60:02}"


class GeminiTranscriber:
    """https://ai.google.dev/gemini-api/docs/audio-transcription"""

    name = "gemini"

    def __init__(self, api_key: str, model: str, *, transport=None, wait: float = 4) -> None:
        self.model = model
        self._wait = wait
        self._http = httpx.AsyncClient(
            base_url="https://generativelanguage.googleapis.com", timeout=httpx.Timeout(10, read=SECONDS, write=60), transport=transport,
            headers={"x-goog-api-key": api_key, "Api-Revision": "2026-05-20"},
        )

    async def hear(self, sound: bytes, *, speakers: bool) -> tuple[list[Line], TokenUsage | None]:
        """sound = an MP3 of up to 15 minutes. speakers = tell them apart. No lines when nobody speaks."""
        mode = {"type": "verbatim", "timestamp_granularities": ["word"]} | ({"diarization_mode": "speaker"} if speakers else {})
        body = {
            "model": self.model,
            "input": [{"type": "audio", "data": b64encode(sound).decode(), "mime_type": "audio/mp3"}],
            "generation_config": {"transcription_config": {"mode": mode}},
            "store": False,  # Google would otherwise keep the recording for weeks
        }
        found = await self._ask(body)
        used = found.get("usage") or {}
        usage = TokenUsage(
            input_tokens=used.get("total_input_tokens") or 0,
            output_tokens=(used.get("total_output_tokens") or 0) + (used.get("total_thought_tokens") or 0),
            cached_tokens=used.get("total_cached_tokens") or 0,
        ) if used else None
        lines = [
            line for step in found.get("steps") or [] if step.get("type") == "model_output"
            for part in step.get("content") or [] if part.get("type") == "text" for line in _lines(part)
        ]
        return lines, usage

    async def _ask(self, body: dict) -> dict:
        for tried in range(1, TRIES + 1):
            try:
                res = await self._http.post("/v1beta/interactions", json=body)
            except (httpx.ConnectError, httpx.ConnectTimeout) as exc:
                why, again = type(exc).__name__, True
            except httpx.HTTPError as exc:  # it may have been done, and paid for
                why, again = type(exc).__name__, False
            else:
                if res.status_code == 200:
                    return res.json()
                why, again = f"{res.status_code} {_reason(res)}", res.status_code == 429 or res.status_code >= 500
            logger.warning("gemini could not listen: %s", why)
            if not again or tried == TRIES:
                raise HearError(why)
            await asyncio.sleep(self._wait * tried)
        raise AssertionError

    async def aclose(self) -> None:
        await self._http.aclose()


def _reason(res: httpx.Response) -> str:
    try:
        error = res.json()["error"]
        return f"{error.get('status') or error.get('code')}: {str(error.get('message'))[:300]}"
    except (ValueError, KeyError, TypeError, AttributeError):
        return "no reason given"


def _seconds(offset) -> float:
    try:
        return float(str(offset or "0").removesuffix("s"))
    except ValueError:
        return 0.0


def _lines(part: dict) -> list[Line]:
    """Its words as lines of about a sentence or two, each with its time."""
    said = str(part.get("text") or "")
    words = [w for w in part.get("annotations") or [] if w.get("type") == "word_info"]
    if not words:
        return [Line(0, "", said.strip())] if said.strip() else []
    raw = said.encode()  # places in it are counted in bytes
    placed = all(isinstance(w.get(k), int) for w in words for k in ("start_index", "end_index"))
    lines: list[Line] = []
    first = 0
    for n, word in enumerate(words):
        length = _seconds(word.get("end_offset")) - _seconds(words[first].get("start_offset"))
        last = n + 1 == len(words)
        ends = str(word.get("text") or "").rstrip("\"'”’)").endswith((".", "?", "!", "।", "。", "？", "！"))
        if last or words[n + 1].get("speaker") != word.get("speaker") or length >= LONGEST_LINE or (ends and length >= LINE_SECONDS):
            some = words[first : n + 1]
            if placed:  # keeps the spaces as they were, since some languages have none
                until = len(raw) if last else words[n + 1]["start_index"]
                text = raw[some[0]["start_index"] : until].decode(errors="ignore")
            else:
                text = " ".join(str(w.get("text") or "") for w in some)
            if text.strip():
                lines.append(Line(_seconds(some[0].get("start_offset")), str(word.get("speaker") or ""), " ".join(text.split())))
            first = n + 1
    return lines


def as_parts(lines: list[Line], first: int = 1) -> list[Part]:
    """About a minute in each. Who speaks is only said when there is more than one."""
    names = {s: f"Speaker {n}" for n, s in enumerate(dict.fromkeys(line.speaker for line in lines if line.speaker), 1)}
    parts: list[Part] = []
    some: list[str] = []
    began = 0.0
    for n, line in enumerate(lines):
        began = line.at if not some else began
        who = f" {names[line.speaker]}:" if len(names) > 1 and line.speaker else ""
        some.append(f"[{clock(line.at)}]{who} {line.words}")
        if n + 1 == len(lines) or lines[n + 1].at - began >= PART_SECONDS:
            parts.append(Part(first + len(parts), "", "\n".join(some)))
            some = []
    return parts
