"""Routines that start when something happens. A new kind needs a module like email.py, with a Source class, and a line in build_sources and _KINDS."""

from typing import Any

from jarvis_ai.triggers import email, github, linear, notion, page, webhook
from jarvis_ai.triggers.base import Event, Found, NotConnected, Source, TriggerError

_KINDS = {"email": email, "page": page, "webhook": webhook, "github": github, "linear": linear, "notion": notion}


def build_sources(google=None, web=None, store=None, apps=None) -> dict[str, Source]:
    """store = where the calls to a routine's address, and what GitHub tells us, are kept."""
    return {
        "email": email.EmailSource(google), "page": page.PageSource(web), "webhook": webhook.WebhookSource(store),
        "github": github.GitHubSource(apps, store), "linear": linear.LinearSource(apps), "notion": notion.NotionSource(apps),
    }


def tidy(trigger: dict[str, Any]) -> dict[str, Any]:
    """Checked and in one fixed form. Raises TriggerError."""
    if trigger.get("kind") not in _KINDS:
        raise TriggerError("A routine can’t start from that yet.")
    return _KINDS[trigger["kind"]].tidy(trigger)


def unfinished(trigger: dict[str, Any]) -> bool:
    """A draft where the user still has to say which emails, which page or which status."""
    return _KINDS[trigger["kind"]].unfinished(trigger)


def describe(trigger: dict[str, Any]) -> str:
    return _KINDS[trigger["kind"]].describe(trigger)


__all__ = ["Event", "Found", "NotConnected", "Source", "TriggerError", "build_sources", "describe", "tidy", "unfinished"]
