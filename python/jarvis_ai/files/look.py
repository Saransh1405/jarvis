"""What a file really is, whatever its name says, and getting it ready for an AI model."""

import asyncio
import json
import os
import sys
import tempfile
import zipfile
from contextlib import asynccontextmanager
from dataclasses import dataclass
from io import BytesIO
from pathlib import Path

from PIL import Image, ImageOps

from jarvis_ai.files.office import decode

PDF = "application/pdf"
IMAGES = {"image/png": "PNG", "image/jpeg": "JPEG", "image/webp": "WEBP", "image/gif": "GIF"}
_OFFICE = "application/vnd.openxmlformats-officedocument."
CSV = "text/csv"
OFFICE = {  # what office.py calls each
    f"{_OFFICE}wordprocessingml.document": "docx",
    f"{_OFFICE}spreadsheetml.sheet": "xlsx",
    f"{_OFFICE}presentationml.presentation": "pptx",
    CSV: "csv",
}
READABLE = {PDF, *IMAGES, *OFFICE}
RECORDINGS = {  # what recording.py opens each as
    "audio/mpeg": "mp3", "audio/mp4": "mov", "audio/wav": "wav", "audio/ogg": "ogg", "audio/flac": "flac", "audio/aac": "aac", "audio/webm": "matroska",
    "video/mp4": "mov", "video/quicktime": "mov", "video/webm": "matroska",
}
_ALSO = {  # other names browsers use
    "audio/mp3": "audio/mpeg", "audio/x-m4a": "audio/mp4", "audio/m4a": "audio/mp4", "audio/x-wav": "audio/wav", "audio/wave": "audio/wav",
    "audio/vnd.wave": "audio/wav", "audio/x-flac": "audio/flac", "audio/opus": "audio/ogg", "application/ogg": "audio/ogg", "audio/x-aac": "audio/aac",
    "video/x-m4v": "video/mp4",
}
_STILL_PICTURES = (b"heic", b"heix", b"hevc", b"heim", b"heis", b"mif1", b"msf1", b"avif", b"avis")  # phone photos, in the same box as a video
MOST_PIXELS = 50_000_000  # a 48-megapixel phone photo fits; opening more would take too much memory
SIDE = 2000  # models shrink bigger images anyway
SMALL_ENOUGH = 3_000_000
TEXT_CHARS = 200_000
PDF_SECONDS = 40  # Office files too
RECORDING_SECONDS = 240

BAD_IMAGE = "I couldn’t open that image. It may be damaged."
BAD_PDF = "I couldn’t open that PDF. It may be damaged."
BAD_OFFICE = "I couldn’t open that file. It may be damaged or too long."
BAD_RECORDING = "I couldn’t open that recording. It may be damaged."
OLD_OFFICE = "That file is in an older Office format or has a password. Save it as .docx, .xlsx or .pptx without a password and attach that."


class FileError(Exception):
    """Worded for the user."""

    def __init__(self, message: str, status_code: int = 422) -> None:
        super().__init__(message)
        self.status_code = status_code


def _office_kind(data: bytes) -> str | None:
    try:
        with zipfile.ZipFile(BytesIO(data)) as packed:
            inside = set(packed.namelist())
    except (zipfile.BadZipFile, ValueError, OSError, NotImplementedError):
        return None
    main = {"docx": "word/document.xml", "xlsx": "xl/workbook.xml", "pptx": "ppt/presentation.xml"}
    return next((mime for mime, kind in OFFICE.items() if main.get(kind) in inside), None)


def plain_mime(mime: str) -> str:
    """One name for each kind. A browser may add what is inside, such as audio/webm;codecs=opus."""
    mime = mime.partition(";")[0].strip().lower()
    return _ALSO.get(mime, mime)


def recording_kind(head: bytes) -> str | None:
    """From its first bytes. Whether one that can hold both is sound or video only shows when it is opened."""
    if head[4:8] == b"ftyp":
        brand = head[8:12]
        if brand in _STILL_PICTURES:
            return None
        return "audio/mp4" if brand in (b"M4A ", b"M4B ") else "video/quicktime" if brand == b"qt  " else "video/mp4"
    if head.startswith(b"\x1aE\xdf\xa3"):
        return "video/webm"
    if head[:4] == b"RIFF" and head[8:12] == b"WAVE":
        return "audio/wav"
    if head.startswith((b"OggS", b"fLaC", b"ID3")):
        return {b"O": "audio/ogg", b"f": "audio/flac", b"I": "audio/mpeg"}[head[:1]]
    if len(head) > 1 and head[0] == 0xFF and head[1] & 0xE0 == 0xE0:
        if head[1] & 0xF6 == 0xF0:
            return "audio/aac"
        return "audio/mpeg" if head[1] & 0x06 else None
    return None


def is_old_office(data: bytes) -> bool:
    """.doc, .xls and .ppt, and new ones with a password."""
    return data.startswith(b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1")


def kind_of(data: bytes, name: str = "") -> str | None:
    """Its type, from what is in it. Only a CSV needs its name, since it is plain text. None = one I can't read."""
    if data.startswith(b"\x89PNG\r\n\x1a\n"):
        return "image/png"
    if data.startswith(b"\xff\xd8\xff"):
        return "image/jpeg"
    if data.startswith((b"GIF87a", b"GIF89a")):
        return "image/gif"
    if data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        return "image/webp"
    if data.startswith(b"PK\x03\x04"):
        return _office_kind(data)
    if b"%PDF-" in data[:1024]:
        return PDF
    if found := recording_kind(data):
        return found
    return CSV if name.lower().endswith(".csv") and decode(data) is not None else None


def _open(data: bytes) -> Image.Image:
    try:
        image = Image.open(BytesIO(data), formats=list(IMAGES.values()))
    except Exception:  # Pillow raises many kinds for damaged files
        raise FileError(BAD_IMAGE) from None
    if image.width * image.height > MOST_PIXELS:
        raise FileError("That image is too large. I can read up to 50 megapixels.")
    return image


def check_image(data: bytes) -> None:
    _open(data).close()


def size_of(data: bytes) -> tuple[int, int]:
    """Width and height as the picture is shown. A phone may save one on its side."""
    with _open(data) as image:
        width, height = image.size
        return (height, width) if image.getexif().get(0x0112, 1) >= 5 else (width, height)


def shrink(data: bytes, mime: str) -> tuple[bytes, str]:
    """An image every provider accepts, no bigger than a model can use. GIFs become their first frame."""
    with _open(data) as image:
        if mime != "image/gif" and max(image.size) <= SIDE and len(data) <= SMALL_ENOUGH:
            return data, mime
        try:
            image.draft("RGB", (SIDE, SIDE))  # lets a JPEG open at a smaller size straight away
            shown = ImageOps.exif_transpose(image)
            clear = shown.has_transparency_data
            shown = shown.convert("RGBA" if clear else "RGB")
            shown.thumbnail((SIDE, SIDE))
            if clear:
                white = Image.new("RGB", shown.size, "white")
                white.paste(shown, mask=shown.getchannel("A"))
                shown = white
            out = BytesIO()
            shown.save(out, "JPEG", quality=88)
        except Exception:
            raise FileError(BAD_IMAGE) from None
    return out.getvalue(), "image/jpeg"


async def _read(script: str, arguments: list[str], data: bytes, problem: str, seconds: float = PDF_SECONDS) -> dict:
    """What a script of ours finds in a file, in a process of its own."""
    # Only what Python needs to start, so none of our keys are in reach of what opens the file.
    env = {k: os.environ[k] for k in ("PATH", "PYTHONPATH") if k in os.environ}
    child = await asyncio.create_subprocess_exec(
        sys.executable, "-P", str(Path(__file__).with_name(script)), *arguments,
        stdin=asyncio.subprocess.PIPE, stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.DEVNULL, env=env,
    )
    try:
        out, _ = await asyncio.wait_for(child.communicate(data), seconds)
        return json.loads(out)
    except (TimeoutError, ValueError, OSError):
        raise FileError(problem) from None
    finally:
        if child.returncode is None:
            child.kill()
            await child.wait()


async def read_office(data: bytes, mime: str) -> dict:
    """{"about", "parts"}, see office.py. Raises FileError when it can't be opened."""
    return await _read("office.py", [OFFICE[mime]], data, BAD_OFFICE)


async def add_up(data: bytes, mime: str, ask: dict) -> dict:
    """Sums and counts of a sheet, see office.py."""
    return await _read("office.py", [OFFICE[mime], json.dumps(ask)], data, BAD_OFFICE)


async def read_pdf(data: bytes, most_text: int = 0) -> dict:
    """{"pages", "text"}. Raises FileError when it can't be opened."""
    found = await _read("pdf.py", [str(most_text)], data, BAD_PDF)
    if found["locked"]:
        raise FileError("That PDF needs a password. Save a copy without one and attach that.")
    if found["pages"] < 1:
        raise FileError(BAD_PDF)
    return found


@dataclass(frozen=True)
class Recording:
    mime: str
    seconds: float
    sound: list[tuple[bytes, float]]  # MP3 pieces, and where each starts
    stills: list[bytes]  # sheets of pictures from a video

    @property
    def video(self) -> bool:
        return self.mime.startswith("video/")


@asynccontextmanager
async def on_disk():
    """A folder that is gone afterwards. Recordings are large, so they aren't held in memory."""
    with tempfile.TemporaryDirectory(prefix="jarvis-recording-") as folder:
        yield Path(folder)


async def read_recording(path: Path, mime: str, most_seconds: float) -> Recording | None:
    """Its sound and stills, see recording.py. None when it is too long. Raises FileError when it can't be opened."""
    folder = path.with_name("apart")
    folder.mkdir()
    found = await _read("recording.py", [str(path), RECORDINGS[mime], str(folder), str(most_seconds)], b"", BAD_RECORDING, RECORDING_SECONDS)
    if found.get("too_long"):
        return None
    if found.get("broken"):
        raise FileError(BAD_RECORDING)
    kind = mime.partition("/")[2]
    if not found["video"]:
        kind = "mp4" if kind == "quicktime" else kind
    elif RECORDINGS[mime] not in ("mov", "matroska"):  # an old kind of video that browsers don't play
        found |= {"video": False, "stills": []}
    return Recording(
        f"{'video' if found['video'] else 'audio'}/{kind}", found["seconds"],
        [((folder / name).read_bytes(), at) for name, at in found["sound"]], [(folder / name).read_bytes() for name in found["stills"]],
    )
