"""Start a routine when an email arrives in Gmail."""

import re
from datetime import datetime, timedelta, timezone
from email.utils import parseaddr
from typing import Any

from jarvis_ai.google import GoogleError, gmail
from jarvis_ai.google.service import GoogleService
from jarvis_ai.tools.outside import outside_text
from jarvis_ai.triggers.base import Event, Found, NotConnected, TriggerError

LIST = 500  # Gmail's own limit for one page
LOOK_LIMIT = 50  # emails opened in one look
TRY_DAYS = 30
AGENT_EVERY = timedelta(minutes=10)  # Google's agent servers allow only so many calls a day
MAX_SENDERS, MAX_PHRASES, MAX_PHRASE = 20, 10, 80
_SENDER = re.compile(r"(?:[^@\s,;<>\"{}()]+@)?[\w-]+(?:\.[\w-]+)+")
_NOT_NEW = "-in:sent -in:drafts"  # so nothing a bot sends can start a bot


def _phrases(raw: Any) -> list[str]:
    found = [" ".join(re.sub(r"[\"“”{}()]", " ", str(p)).split())[:MAX_PHRASE].strip() for p in raw or []]
    return list(dict.fromkeys(filter(None, found)))


def tidy(raw: dict[str, Any]) -> dict[str, Any]:
    """Raises TriggerError."""
    senders = list(dict.fromkeys(s for s in (str(s).strip().lower().removeprefix("@") for s in raw.get("from") or []) if s))
    if wrong := next((s for s in senders if not _SENDER.fullmatch(s)), None):
        raise TriggerError(f"“{wrong}” isn’t an email address or a domain. Write it like asha@example.com or example.com.")
    subject, words = _phrases(raw.get("subject")), _phrases(raw.get("words"))
    if len(senders) > MAX_SENDERS or max(len(subject), len(words)) > MAX_PHRASES:
        raise TriggerError(f"Use at most {MAX_SENDERS} senders, and {MAX_PHRASES} phrases for the subject or text.")
    if not (senders or subject or words):
        raise TriggerError("Say which emails should start it: who they’re from, or words in the subject or text.")
    return {"kind": "email", "from": senders, "subject": subject, "words": words}


def unfinished(trigger: dict[str, Any]) -> bool:
    return not (trigger["from"] or trigger["subject"] or trigger["words"])


def describe(trigger: dict[str, Any]) -> str:
    """Such as: when an email arrives from acme.com with “invoice” in the subject"""

    def quoted(phrases: list[str]) -> str:
        return " or ".join(f"“{p}”" for p in phrases)

    text = "when an email arrives"
    if trigger["from"]:
        text += f" from {' or '.join(trigger['from'])}"
    if trigger["subject"]:
        text += f" with {quoted(trigger['subject'])} in the subject"
    if trigger["words"]:
        text += f"{' and' if trigger['subject'] else ''} with {quoted(trigger['words'])} in it"
    return text


def _query(trigger: dict[str, Any]) -> str:
    """Any of the senders, and any of the subjects, and any of the words."""
    groups = [
        [f"from:{s}" for s in trigger["from"]],
        [f'subject:"{p}"' for p in trigger["subject"]],
        [f'"{p}"' for p in trigger["words"]],
    ]
    return " ".join([*(f"{{{' '.join(g)}}}" for g in groups if g), _NOT_NEW])


def _from_one_of(sender: str, wanted: list[str]) -> bool:
    """Gmail also finds addresses that only contain the words."""
    address = parseaddr(sender)[1].lower()
    domain = address.rpartition("@")[2]
    return not wanted or any(address == w if "@" in w else domain == w or domain.endswith(f".{w}") for w in wanted)


class EmailSource:
    noun = "email"
    every = timedelta(minutes=1)
    single = False
    most = None
    tool = "search_email"
    denied = "isn’t allowed to read your email. Change that on its page in Bots."

    def __init__(self, google: GoogleService | None) -> None:
        self._google = google
        if getattr(google, "agent", False):
            self.every = AGENT_EVERY

    async def ready(self, user_id: str) -> None:
        if self._google is None:
            raise NotConnected("Gmail isn’t set up on this server yet.")
        status = await self._google.status(user_id)
        if status["status"] != "active" or not status["gmail"]:
            raise NotConnected("Jarvis can’t see your email. Connect Gmail in Apps.")

    async def start(self, user_id: str, trigger: dict[str, Any]) -> None:
        await self.ready(user_id)

    async def look(self, user_id: str, trigger: dict[str, Any], since: datetime, known, state=None) -> Found:
        ids = await self._list(user_id, f"{_query(trigger)} after:{int(since.timestamp())}", LIST)
        seen = await known(ids)
        new = [i for i in reversed(ids) if i not in seen]  # Gmail lists the newest first
        found = Found(more=len(new) > LOOK_LIMIT or len(ids) == LIST)
        for key in new[:LOOK_LIMIT]:
            (found.match if await self._fits(user_id, key, trigger) else found.skip).append(key)
        return found

    async def read(self, user_id: str, key: str) -> Event:
        try:
            mail = await gmail.read(self._google, user_id, key)
        except GoogleError as exc:
            raise TriggerError(str(exc)) from exc
        lines = [f"{name}: {mail[name.lower()]}" for name in ("From", "To", "Subject", "Date")]
        if mail["attachments"]:
            lines.append(f"Attachments: {', '.join(mail['attachments'])}")
        body = (mail["body"] or "(no text)") + ("\n(The rest is cut off.)" if mail["cut"] else "")
        return Event(
            title=" ".join(mail["subject"].split()) or "(no subject)",
            text=f"This email arrived. Its message id, for a reply in the same conversation: {key}\n"
            + outside_text("\n".join(lines) + f"\n\n{body}"),
        )

    async def latest(self, user_id: str, trigger: dict[str, Any], skill_id: str) -> Event | None:
        since = datetime.now(timezone.utc) - timedelta(days=TRY_DAYS)
        for key in await self._list(user_id, f"{_query(trigger)} after:{int(since.timestamp())}", 10):
            if await self._fits(user_id, key, trigger):
                return await self.read(user_id, key)
        return None

    async def _list(self, user_id: str, query: str, limit: int) -> list[str]:
        await self.ready(user_id)
        try:
            return await gmail.message_ids(self._google, user_id, query, limit)
        except GoogleError as exc:
            await self.ready(user_id)  # access can end during the call
            raise TriggerError(str(exc)) from exc

    async def _fits(self, user_id: str, key: str, trigger: dict[str, Any]) -> bool:
        try:
            sender, automatic = await gmail.envelope(self._google, user_id, key)
        except GoogleError as exc:
            raise TriggerError(str(exc)) from exc
        # Two machines answering each other would never stop. Invoices and alerts are only auto-generated, so they count.
        return not automatic.lower().startswith("auto-replied") and _from_one_of(sender, trigger["from"])
