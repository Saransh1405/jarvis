"""Search, read and send mail through the Gmail API."""

import asyncio
import base64
import html
import re
from email.message import EmailMessage
from email.utils import getaddresses
from typing import Any

from jarvis_ai.google.service import GMAIL_READ, GMAIL_SEND, GoogleError, GoogleService

MESSAGES_URL = "https://gmail.googleapis.com/gmail/v1/users/me/messages"
BODY_LIMIT = 6000
_ID = re.compile(r"[A-Za-z0-9_-]{1,128}")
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
