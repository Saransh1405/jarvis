"""Search, read and send mail through the Gmail API."""

import asyncio
import base64
import html
import re
from datetime import datetime
from email.message import EmailMessage
from email.utils import getaddresses
from typing import Any

from jarvis_ai.google.service import GMAIL_READ, GMAIL_SEND, GoogleError, GoogleService

MESSAGES_URL = "https://gmail.googleapis.com/gmail/v1/users/me/messages"
BODY_LIMIT = 6000
_ID = re.compile(r"[A-Za-z0-9_-]{1,128}")
_QUOTE = re.compile(r"(?:^|\n)On [^\n]{5,200}(?:\n[^\n]{0,120})?wrote:[ \t]*(?=\n|$)")
_ADDRESS = re.compile(r"[^@\s,;<>]+@[^@\s,;<>]+\.[^@\s,;<>]+")


async def search(google: GoogleService, user_id: str, query: str, limit: int) -> list[dict[str, str]]:
    data = await google.request(
        user_id, GMAIL_READ, "GET", MESSAGES_URL, params={"q": query, "maxResults": limit}
    )
    found = data.get("messages", [])
    messages = await asyncio.gather(
        *(_metadata(google, user_id, m["id"], ("From", "Subject", "Date")) for m in found)
    )
    return [
        {
            "id": m["id"],
            "from": _header(m, "From"),
            "subject": _header(m, "Subject") or "(no subject)",
            "date": _header(m, "Date"),
            "snippet": html.unescape(m.get("snippet", "")),
        }
        for m in messages
    ]


async def message_ids(google: GoogleService, user_id: str, query: str, limit: int) -> list[str]:
    """Newest first."""
    params = {"q": query, "maxResults": limit}
    return [m["id"] for m in (await google.request(user_id, GMAIL_READ, "GET", MESSAGES_URL, params=params)).get("messages", [])]


async def envelope(google: GoogleService, user_id: str, message_id: str) -> tuple[str, str]:
    """Who sent it, and its Auto-Submitted header."""
    message = await _metadata(google, user_id, message_id, ("From", "Auto-Submitted"))
    return _header(message, "From"), _header(message, "Auto-Submitted").strip()


async def read(google: GoogleService, user_id: str, message_id: str) -> dict[str, Any]:
    message = await google.request(
        user_id, GMAIL_READ, "GET", _message_url(message_id), params={"format": "full"}
    )
    payload = message.get("payload") or {}
    body = _body_text(payload)
    return {
        "from": _header(message, "From"),
        "to": _header(message, "To"),
        "subject": _header(message, "Subject"),
        "date": _header(message, "Date"),
        "body": body[:BODY_LIMIT],
        "cut": len(body) > BODY_LIMIT,
        "attachments": [p["filename"] for p in _parts(payload) if p.get("filename")],
    }


async def find_reply(
    google: GoogleService, user_id: str, senders: list[str], since: datetime
) -> dict[str, Any] | None:
    """The first email from any of these people since then.

    When the user wrote to them in that time, only answers in the same conversation count.
    """
    after = int(since.timestamp())

    async def listed(query: str) -> list[dict[str, str]]:
        params = {"q": f"{query} after:{after}", "maxResults": 25}
        return (await google.request(user_id, GMAIL_READ, "GET", MESSAGES_URL, params=params)).get("messages", [])

    incoming = await listed(f"{{{' '.join(f'from:{a}' for a in senders)}}} -in:sent")
    if not incoming:
        return None
    sent = await listed(f"in:sent {{{' '.join(f'to:{a}' for a in senders)}}}")
    threads = {m["threadId"] for m in sent}
    for found in reversed(incoming):  # Gmail lists the newest first
        if threads and found["threadId"] not in threads:
            continue
        automatic = _header(await _metadata(google, user_id, found["id"], ("Auto-Submitted",)), "Auto-Submitted")
        if automatic and automatic.lower() != "no":
            continue  # an out-of-office note is not an answer
        mail = await read(google, user_id, found["id"])
        return {
            "id": found["id"],
            "from": mail["from"],
            "subject": mail["subject"] or "(no subject)",
            "text": _without_quote(mail["body"]),
        }
    return None


def _without_quote(body: str) -> str:
    """Their own words, without the copy of the earlier email underneath."""
    own = _QUOTE.split(body, maxsplit=1)[0].strip()
    return own or body


async def send(
    google: GoogleService,
    user_id: str,
    *,
    to: list[str],
    subject: str,
    body: str,
    reply_to_message_id: str = "",
) -> None:
    mail = EmailMessage()
    mail["To"] = ", ".join(to)
    mail["Subject"] = " ".join(subject.split())
    payload: dict[str, Any] = {}
    if reply_to_message_id:
        original = await _metadata(google, user_id, reply_to_message_id, ("Message-ID", "References"))
        parent = _header(original, "Message-ID")
        if parent:
            mail["In-Reply-To"] = parent
            mail["References"] = " ".join(f"{_header(original, 'References')} {parent}".split())
        payload["threadId"] = original["threadId"]
    mail.set_content(body)
    payload["raw"] = base64.urlsafe_b64encode(mail.as_bytes()).decode()
    await google.request(user_id, GMAIL_SEND, "POST", f"{MESSAGES_URL}/send", json_body=payload)


def clean_addresses(value: Any) -> list[str]:
    """Bare addresses from a string or a list. Raises ValueError on anything that is not an email address."""
    raw = [value] if isinstance(value, str) else value
    if not isinstance(raw, list) or not all(isinstance(v, str) for v in raw):
        raise ValueError("email addresses must be a list of text")
    cleaned = []
    for _, address in getaddresses([v for v in raw if v.strip()]):
        if not _ADDRESS.fullmatch(address):
            raise ValueError(f"not an email address: {address or raw}")
        cleaned.append(address)
    return cleaned


def _message_url(message_id: str) -> str:
    if not _ID.fullmatch(message_id):
        raise GoogleError("That isn’t a Gmail message id. Search for the email first.")
    return f"{MESSAGES_URL}/{message_id}"


async def _metadata(
    google: GoogleService, user_id: str, message_id: str, headers: tuple[str, ...]
) -> dict[str, Any]:
    return await google.request(
        user_id,
        GMAIL_READ,
        "GET",
        _message_url(message_id),
        params=[("format", "metadata"), *(("metadataHeaders", h) for h in headers)],
    )


def _header(message: dict[str, Any], name: str) -> str:
    for header in (message.get("payload") or {}).get("headers", []):
        if header.get("name", "").lower() == name.lower():
            return header.get("value", "")
    return ""


def _parts(payload: dict[str, Any]):
    yield payload
    for part in payload.get("parts", []):
        yield from _parts(part)


def _body_text(payload: dict[str, Any]) -> str:
    by_type: dict[str, str] = {}
    for part in _parts(payload):
        data = (part.get("body") or {}).get("data")
        kind = part.get("mimeType", "")
        if data and not part.get("filename") and kind not in by_type:
            raw = base64.urlsafe_b64decode(data + "=" * (-len(data) % 4))
            by_type[kind] = raw.decode("utf-8", errors="replace")  # Gmail gives text as UTF-8
    if by_type.get("text/plain", "").strip():
        return by_type["text/plain"].strip()
    return _html_to_text(by_type.get("text/html", ""))


def _html_to_text(source: str) -> str:
    text = re.sub(r"(?is)<(script|style|head)\b.*?</\1>", " ", source)
    text = re.sub(r"(?i)<br\s*/?>|</(p|div|tr|li|h[1-6])>", "\n", text)
    text = html.unescape(re.sub(r"<[^>]+>", " ", text))
    lines = (" ".join(line.split()) for line in text.splitlines())
    return re.sub(r"\n{3,}", "\n\n", "\n".join(lines)).strip()
