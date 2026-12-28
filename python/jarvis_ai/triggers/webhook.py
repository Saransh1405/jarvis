"""Start a routine when another app calls its private address."""

import json
import re
from datetime import datetime, timedelta
from hashlib import sha256
from typing import Any
from urllib.parse import parse_qsl

from jarvis_ai.tools.outside import outside_text
from jarvis_ai.triggers.base import Event, Found, TriggerError

MAX_SHOWN = 12_000  # characters the bot is shown
MAX_WAITING = 100  # for one routine, then callers are told to slow down
_TITLES = ("title", "subject", "name", "event", "type", "action", "message", "text")


def tidy(raw: dict[str, Any]) -> dict[str, Any]:
    return {"kind": "webhook"}


def unfinished(trigger: dict[str, Any]) -> bool:
    return False


def describe(trigger: dict[str, Any]) -> str:
    return "when another app calls its address"


def hashed(key: str) -> str:
    """The keys are long and random, so a plain hash is enough."""
    return sha256(key.encode()).hexdigest()


def _title(data: Any) -> str:
    """Something in it that says what it is about, or ""."""
    if not isinstance(data, dict):
        return ""
    for name in _TITLES:
        value = data.get(name)
        if isinstance(value, str) and value.strip():
            return " ".join(value.split())[:80]
    return next((found for value in data.values() if isinstance(value, dict) and (found := _title(value))), "")


def _of(data: dict[str, Any], name: str) -> dict[str, Any]:
    return found if isinstance(found := data.get(name), dict) else {}


def _github(data: Any) -> str:
    """What happened on GitHub, such as: Pull request #12 opened: Fix login. "" = not from GitHub."""
    if not isinstance(data, dict) or not _of(data, "sender").get("login") or not _of(data, "repository").get("full_name"):
        return ""
    did = str(data.get("action") or "").replace("_", " ")
    pull, issue, review, comment = (_of(data, n) for n in ("pull_request", "issue", "review", "comment"))
    if pull and _of(data, "pull_request").get("merged") is True and did == "closed":
        did = "merged"
    thing = f"Pull request #{pull.get('number')}" if pull else f"{'Pull request' if issue.get('pull_request') else 'Issue'} #{issue.get('number')}" if issue else ""
    title = str((pull or issue).get("title") or "")
    if review and not comment:
        return f"{thing} review {str(review.get('state') or did).replace('_', ' ')}: {title}"
    if comment:
        return f"{thing or 'Commit'} comment {did}{f': {title}' if title else ''}"
    if thing:
        return f"{thing} {did}: {title}"
    for name, label in (("check_run", "Check"), ("workflow_run", "Workflow"), ("check_suite", "Checks"), ("workflow_job", "Job")):
        if run := _of(data, name):
            what = run.get("name") or run.get("head_branch") or ""
            return f"{label} {str(run.get('conclusion') or did).replace('_', ' ')}: {what}"
    if release := _of(data, "release"):
        return f"Release {did}: {release.get('name') or release.get('tag_name')}"
    if isinstance(data.get("commits"), list) and data.get("ref"):
        first = str(_of(data, "head_commit").get("message") or "").partition("\n")[0]
        return f"Push to {str(data['ref']).removeprefix('refs/heads/').removeprefix('refs/tags/')}{f': {first}' if first else ''}"
    return ""


def is_test(data: Any) -> bool:
    """GitHub says hello when a webhook is added. That is nothing to work on."""
    return isinstance(data, dict) and "zen" in data and "hook_id" in data


def _shorter(data: Any) -> Any:
    """GitHub sends dozens of addresses for its own API with everything. Without them, more of what people wrote fits."""
    if isinstance(data, dict):
        return {k: _shorter(v) for k, v in data.items() if k not in ("node_id", "_links", "url", "gravatar_id") and (not k.endswith("_url") or k == "html_url")}
    return [_shorter(x) for x in data] if isinstance(data, list) else data


def event_of(body: bytes, content_type: str) -> Event | None:
    """What was sent, in any form, as something the bot can read. None = only a test of the connection."""
    text = body.decode("utf-8", errors="replace").replace("\x00", "").strip()
    data: Any = None
    if "x-www-form-urlencoded" in content_type.lower():
        data = dict(parse_qsl(text))
        if isinstance(inner := data.get("payload"), str):  # a form around JSON
            try:
                data = json.loads(inner)
            except ValueError:
                pass
    else:
        try:
            data = json.loads(text)
        except (ValueError, RecursionError):
            pass
    if is_test(data):
        return None
    if github := _github(data):
        data = _shorter(data)
    if data is not None:
        try:
            text = json.dumps(data, ensure_ascii=False, indent=1)
        except RecursionError:
            pass
    # JSON may hold half of an emoji or a zero byte, which the database refuses.
    text = re.sub(r"\\u0000", "", text).encode("utf-8", errors="replace").decode()
    title = (" ".join(github.split())[:120] or _title(data)).encode("utf-8", errors="replace").decode().replace("\x00", "")
    if len(text) > MAX_SHOWN:
        text = text[:MAX_SHOWN].rstrip() + "\n(The rest is cut off.)"
    return Event(title=title or "New call", text="Another app called this routine’s private address and sent this:\n" + outside_text(text or "(nothing)"))


class WebhookSource:
    """Calls are stored as they come in, see Skills.received, so there is nothing to look for."""

    noun = "call"
    every = timedelta(minutes=1)  # to start the ones still waiting
    single = False
    most = None
    tool = ""  # anyone the user gives the address to may start it
    denied = ""

    def __init__(self, store) -> None:
        self._store = store

    async def ready(self, user_id: str) -> None:
        pass

    async def start(self, user_id: str, trigger: dict[str, Any]) -> None:
        pass

    async def look(self, user_id: str, trigger: dict[str, Any], since: datetime, known, state=None) -> Found:
        return Found()

    async def read(self, user_id: str, key: str) -> Event:
        raise TriggerError("That call isn’t kept any more.")

    async def latest(self, user_id: str, trigger: dict[str, Any], skill_id: str) -> Event:
        event = await self._store.last_call(skill_id)
        if event is None:
            raise TriggerError("Nothing was sent to its address yet. Send a test from your other app first, then try again. That works while the routine is off too.")
        return event
