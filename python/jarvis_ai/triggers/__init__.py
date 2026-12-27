"""Routines that start when something happens. A new kind needs a Source class, and a line in each function here."""

from typing import Any

from jarvis_ai.triggers import email
from jarvis_ai.triggers.base import Event, Found, NotConnected, Source, TriggerError


def build_sources(google=None) -> dict[str, Source]:
    return {"email": email.EmailSource(google)}


def tidy(trigger: dict[str, Any]) -> dict[str, Any]:
    """Checked and in one fixed form. Raises TriggerError."""
    if trigger.get("kind") != "email":
        raise TriggerError("A routine can’t start from that yet.")
    return email.tidy(trigger)


def describe(trigger: dict[str, Any]) -> str:
    return email.describe(trigger)


__all__ = ["Event", "Found", "NotConnected", "Source", "TriggerError", "build_sources", "describe", "tidy"]
