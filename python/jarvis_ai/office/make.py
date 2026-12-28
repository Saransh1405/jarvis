"""From what a model gives to the bytes of a file."""

import re
from typing import Any

from jarvis_ai.office.pdf import write_pdf
from jarvis_ai.office.sheet import write_sheet
from jarvis_ai.office.slides import write_slides
from jarvis_ai.office.text import MakeError, plain, read
from jarvis_ai.office.word import write_word

_OFFICE = "application/vnd.openxmlformats-officedocument."
KINDS = {
    "docx": f"{_OFFICE}wordprocessingml.document",
    "pdf": "application/pdf",
    "xlsx": f"{_OFFICE}spreadsheetml.sheet",
    "pptx": f"{_OFFICE}presentationml.presentation",
}
MOST_TEXT = 150_000
MOST_BLOCKS = 4_000
_NOT_XML = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\ud800-\udfff\ufffe\uffff]")  # Office files can't hold these


def _clean(value: Any) -> Any:
    if isinstance(value, str):
        return _NOT_XML.sub("", value)
    if isinstance(value, list):
        return [_clean(v) for v in value]
    return {k: _clean(v) for k, v in value.items()} if isinstance(value, dict) else value


def _list(content: dict, key: str) -> list[dict]:
    found = content.get(key)
    if not isinstance(found, list) or not all(isinstance(x, dict) for x in found):
        raise MakeError(f"“{key}” must be a list of objects.")
    return found


def make(kind: str, title: str, content: dict[str, Any], shown: list[str] | None = None) -> bytes:
    """Slow for long ones, so call it in a thread. Raises MakeError, worded for the model. shown = see write_sheet."""
    title, content = _clean(title), _clean(content)
    if kind == "xlsx":
        return write_sheet(title, _list(content, "sheets"), shown)
    if kind == "pptx":
        return write_slides(str(content.get("title") or title), str(content.get("subtitle") or ""), _list(content, "slides"))
    if kind not in ("docx", "pdf"):
        raise MakeError("The format must be docx or pdf.")
    markdown = str(content.get("markdown") or "")
    if len(markdown) > MOST_TEXT:
        raise MakeError("That is too long for one file. Split it into parts.")
    blocks = read(markdown)
    if not any(plain(b.runs).strip() or b.rows for b in blocks):
        raise MakeError("The document is empty. Write its full text in “markdown”.")
    if len(blocks) > MOST_BLOCKS:
        raise MakeError("That is too long for one file. Split it into parts.")
    return (write_word if kind == "docx" else write_pdf)(title, blocks)
