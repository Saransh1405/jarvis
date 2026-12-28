"""The user changes the text of an email or a comment before saying yes to it."""

from dataclasses import replace
from typing import Any

from jarvis_ai.actions.models import PendingActionRecord
from jarvis_ai.apps.catalog import app_tool

MAX_TEXT = 20_000
_ONE_LINE = ("subject", "title")
_OWN = {"send_email": ("subject", "body")}


class EditError(Exception):
    """Worded for the user."""


def editable(tool_name: str, arguments: dict[str, Any]) -> list[str]:
    """What the user may rewrite: only words. Who gets it and where it goes stay as they were shown."""
    found = app_tool(tool_name)
    names = found[1].edit if found else _OWN.get(tool_name, ())
    return [name for name in names if isinstance(arguments.get(name), str)]


def with_edits(record: PendingActionRecord, edits: dict[str, str] | None) -> tuple[PendingActionRecord, str]:
    """The action as the user wants it, and what to tell the model about that, or "" when nothing changed. Raises EditError."""
    allowed, changed = editable(record.tool_name, record.arguments), {}
    for name, value in (edits or {}).items():
        if name not in allowed:
            raise EditError("That part can’t be changed here. Say no and ask for what you want instead.")
        text = " ".join(value.split()) if name in _ONE_LINE else value.strip()
        if not text:
            raise EditError(f"The {name.replace('_', ' ')} can’t be empty.")
        if len(text) > MAX_TEXT:
            raise EditError(f"The {name.replace('_', ' ')} is too long. Keep it under {MAX_TEXT:,} characters.")
        if text != record.arguments[name].strip():
            changed[name] = text
    if not changed:
        return record, ""
    said = "\n".join(f"{name}: {text}" for name, text in changed.items())
    note = f"\n(The user rewrote this before approving it. What was used instead of your text:\n{said})"
    return replace(record, arguments={**record.arguments, **changed}), note
