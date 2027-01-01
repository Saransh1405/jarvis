"""Gmail through Google's agent server. The functions of gmail.py, which calls these when the server is set to use them.

Two things it cannot do: hand over the files in an email, and give an email's headers. The one header we need,
Auto-Submitted, is read from the raw email, which Google gives only for an email without files.
"""

import base64
import binascii
import re
from datetime import datetime, timezone
from email import message_from_bytes, policy
from email.utils import parsedate_to_datetime
from typing import Any

from jarvis_ai.google import mcp
from jarvis_ai.google.service import GMAIL_READ, GMAIL_SEND, GoogleError, GoogleService

PAGE = 50  # conversations Google gives at once
_AFTER = re.compile(r"\bafter:(\d{9,})\b")
NO_FILES = "Google’s agent server for Gmail can’t hand over the files in an email, so Jarvis can’t open them. Open it in Gmail and attach the file here."


async def _call(google: GoogleService, user_id: str, tool: str, args: dict[str, Any], **kind: Any) -> dict[str, Any]:
    scope = GMAIL_SEND if kind.get("writes") else GMAIL_READ
    return await mcp.call(google, user_id, scope, "gmail", tool, args, **kind)


def _when(message: dict[str, Any]) -> float | None:
    """Seconds since 1970."""
    if str(message.get("internalDate") or "").isdigit():
        return int(message["internalDate"]) / 1000
    said = str(message.get("date") or "")
    for read in (lambda: datetime.fromisoformat(said), lambda: parsedate_to_datetime(said)):
        try:
            moment = read()
        except (ValueError, TypeError):
            continue
        return (moment if moment.tzinfo else moment.replace(tzinfo=timezone.utc)).timestamp()
    return None


async def _conversations(google: GoogleService, user_id: str, query: str, limit: int) -> list[dict[str, Any]]:
    found = await _call(google, user_id, "search_threads", {"query": query, "pageSize": min(limit, PAGE)})
    return found.get("threads") or []


async def _messages(google: GoogleService, user_id: str, query: str, limit: int) -> list[dict[str, Any]]:
    """The emails of the matching conversations, newest first, each with its threadId.

    Google matches whole conversations, so after: is checked again here for each email.
    """
    after = int(m[1]) if (m := _AFTER.search(query)) else 0
    messages = []
    for thread in await _conversations(google, user_id, query, limit):
        for message in thread.get("messages") or []:
            labels, when = message.get("labelIds") or [], _when(message)
            if "DRAFT" in labels or (when is not None and when < after) or ("-in:sent" in query and "SENT" in labels):
                continue
            messages.append({**message, "threadId": thread.get("id", ""), "when": when or 0})
    return sorted(messages, key=lambda m: m["when"], reverse=True)


async def search(google: GoogleService, user_id: str, query: str, limit: int) -> list[dict[str, str]]:
    seen, out = set(), []
    for m in await _messages(google, user_id, query, limit):
        if m["threadId"] in seen:
            continue  # one line for each conversation, its newest email
        seen.add(m["threadId"])
        out.append({
            "id": m["id"],
            "from": m.get("sender", ""),
            "subject": m.get("subject") or "(no subject)",
            "date": m.get("date", ""),
            "snippet": m.get("snippet", ""),
        })
    return out[:limit]


async def message_ids(google: GoogleService, user_id: str, query: str, limit: int) -> list[str]:
    return [m["id"] for m in await _messages(google, user_id, query, limit)][:limit]


async def envelope(google: GoogleService, user_id: str, message_id: str) -> tuple[str, str]:
    try:
        raw = (await _call(google, user_id, "get_message", {"messageId": message_id, "messageFormat": "RAW"})).get("raw")
    except GoogleError:
        raw = None  # it has files, so it is not a machine's "I'm away" note
    if raw:
        headers = message_from_bytes(_raw_bytes(raw), policy=policy.default)
        return str(headers["From"] or ""), str(headers["Auto-Submitted"] or "").strip()
    message = await _call(google, user_id, "get_message", {"messageId": message_id, "messageFormat": "METADATA_ONLY"})
    return message.get("sender", ""), ""


def _raw_bytes(raw: str) -> bytes:
    if "\n" in raw or ":" in raw:
        return raw.encode()
    try:
        return base64.urlsafe_b64decode(raw + "=" * (-len(raw) % 4))
    except (binascii.Error, ValueError):
        return raw.encode()


async def read(google: GoogleService, user_id: str, message_id: str, limit: int, plain) -> dict[str, Any]:
    """plain = turns an HTML body into text."""
    args = {"messageId": message_id, "messageFormat": "PLAIN_TEXT"}
    message = await _call(google, user_id, "get_message", args)
    body = str(message.get("plaintextBody") or "").strip()
    if not body:
        full = await _call(google, user_id, "get_message", {**args, "messageFormat": "FULL_CONTENT"})
        body = str(full.get("plaintextBody") or "").strip() or plain(str(full.get("htmlBody") or ""))
    return {
        "from": message.get("sender", ""),
        "to": ", ".join(message.get("toRecipients") or []),
        "subject": message.get("subject", ""),
        "date": message.get("date", ""),
        "body": body[:limit],
        "cut": len(body) > limit,
        "attachments": [a.get("filename", "") for a in message.get("attachments") or [] if a.get("filename")],
    }


async def replies(google: GoogleService, user_id: str, senders: list[str], since: datetime) -> list[dict[str, Any]]:
    """Emails from any of these people that may answer the user, oldest first. See gmail.find_reply."""
    after = int(since.timestamp())
    incoming = await _messages(google, user_id, f"{{{' '.join(f'from:{a}' for a in senders)}}} -in:sent after:{after}", 25)
    incoming = [m for m in incoming if any(a.lower() in str(m.get("sender", "")).lower() for a in senders)]
    if not incoming:
        return []
    sent = await _conversations(google, user_id, f"in:sent {{{' '.join(f'to:{a}' for a in senders)}}} after:{after}", 25)
    threads = {t.get("id") for t in sent}
    return [m for m in reversed(incoming) if not threads or m["threadId"] in threads]


async def send(
    google: GoogleService,
    user_id: str,
    *,
    to: list[str],
    subject: str,
    body: str,
    reply_to_message_id: str,
    files: list[tuple[str, str, bytes]],
) -> None:
    args: dict[str, Any] = {"to": to, "subject": " ".join(subject.split()), "body": body}
    if reply_to_message_id:
        original = await _call(google, user_id, "get_message", {"messageId": reply_to_message_id, "messageFormat": "METADATA_ONLY"})
        args["replyThreadId"] = original.get("threadId", "")
    if files:
        args["attachments"] = [
            {"filename": name, "mimeType": mime, "content": base64.b64encode(data).decode()} for name, mime, data in files
        ]
    # send_email always asks the user on these servers, so reaching here means they said yes.
    await _call(google, user_id, "send_message", args, writes=True, approved=True)
