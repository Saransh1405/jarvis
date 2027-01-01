"""Talks to Google's agent (MCP) servers for Gmail, Calendar, Drive, Docs, Sheets and Slides.

Google requires these for AI tools from 1 February 2027. Each call stands alone: there is no session to open.
Before some changes Google asks whether the user agrees. We answer yes only when the user said yes to that very call
in Jarvis. Otherwise nothing is done and NeedsYes is raised.
"""

import json
import logging
from typing import Any

from jarvis_ai.google.service import UNSURE, GoogleError, GoogleService

logger = logging.getLogger(__name__)

PROTOCOL = "2026-07-28"
CLIENT = {"name": "Jarvis", "version": "1.0"}
MOST_ANSWER = 20_000_000
QUESTION = "approval_choice"


class NeedsYes(GoogleError):
    """Google wants the user's own yes for this call, and Jarvis has not asked them."""


def url(server: str) -> str:
    return f"https://{server}mcp.googleapis.com/mcp/v1"


async def call(
    google: GoogleService,
    user_id: str,
    scope: str,
    server: str,
    tool: str,
    arguments: dict[str, Any],
    *,
    writes: bool = False,
    approved: bool = False,
) -> dict[str, Any]:
    """approved = the user said yes to exactly this. Raises GoogleError."""
    meta = {
        "io.modelcontextprotocol/protocolVersion": PROTOCOL,
        "io.modelcontextprotocol/clientInfo": CLIENT,
        "io.modelcontextprotocol/clientCapabilities": {"elicitation": {"form": {}}},
    }
    params: dict[str, Any] = {"name": tool, "arguments": arguments, "_meta": meta}
    result = await _send(google, user_id, scope, server, params, writes)
    if result.get("resultType") == "input_required":
        if not approved:
            raise NeedsYes("Google wants your yes before this is done, so nothing was changed.")
        choices = _choices(result)
        if "ALLOW_ONCE" not in choices:
            logger.warning("google %s.%s asked something we can't answer", server, tool)
            raise GoogleError("Google asked for something Jarvis can’t answer, so nothing was changed.")
        answer = {QUESTION: {"action": "accept", "content": {QUESTION: "ALLOW_ONCE"}}}
        again = {**params, "inputResponses": answer}
        if "requestState" in result:
            again["requestState"] = result["requestState"]
        result = await _send(google, user_id, scope, server, again, writes)
        if result.get("resultType") == "input_required":
            raise GoogleError("Google kept asking for a yes, so nothing was changed.")
    if result.get("isError"):
        message = " ".join(_texts(result))[:300]
        logger.warning("google %s.%s failed: %s", server, tool, message)
        raise GoogleError(f"Google didn’t do that: {message or 'no reason given'}")
    return _data(result)


def _choices(result: dict[str, Any]) -> list[str]:
    try:
        schema = result["inputRequests"][QUESTION]["params"]["requestedSchema"]
        return list(schema["properties"][QUESTION]["enum"])
    except (KeyError, TypeError):
        return []


async def _send(
    google: GoogleService, user_id: str, scope: str, server: str, params: dict[str, Any], writes: bool
) -> dict[str, Any]:
    headers = {
        "Accept": "application/json, text/event-stream",
        "MCP-Protocol-Version": PROTOCOL,
        "Mcp-Method": "tools/call",
        "Mcp-Name": params["name"],
    }
    body = {"jsonrpc": "2.0", "id": 1, "method": "tools/call", "params": params}
    resp = await google.post(user_id, scope, url(server), body, headers, writes=writes)
    if resp.status_code == 429:
        raise GoogleError("Google is limiting requests. Try again later.")
    if resp.status_code == 401:
        raise GoogleError("Google access has ended. Reconnect Google in Apps.")
    if resp.status_code >= 500:
        raise GoogleError(UNSURE if writes else "Google had a problem. Try again in a moment.")
    message = _message(resp.text[:MOST_ANSWER])
    if message is None or "error" in message or not isinstance(message.get("result"), dict):
        detail = str(((message or {}).get("error") or {}).get("message") or resp.status_code)[:300]
        logger.warning("google %s.%s refused: %s", server, params["name"], detail)
        if "has not been used" in detail or "is disabled" in detail:
            raise GoogleError("This Google service is turned off for Jarvis’s Google Cloud project. Enable it in Google Cloud.")
        raise GoogleError(f"Google didn’t accept that: {detail}")
    return message["result"]


def _message(text: str) -> dict[str, Any] | None:
    """The answer, sent either as JSON or as a stream of events."""
    found = [text, *(line[5:].strip() for line in text.splitlines() if line.startswith("data:"))]
    for raw in found:
        try:
            data = json.loads(raw)
        except ValueError:
            continue
        if isinstance(data, dict) and ("result" in data or "error" in data):
            return data
    return None


def _texts(result: dict[str, Any]) -> list[str]:
    return [str(c.get("text") or "") for c in result.get("content") or [] if isinstance(c, dict) and c.get("type") == "text"]


def _data(result: dict[str, Any]) -> dict[str, Any]:
    if isinstance(result.get("structuredContent"), dict):
        return result["structuredContent"]
    text = "\n".join(_texts(result))
    try:
        data = json.loads(text)
    except ValueError:
        return {"text": text}
    return data if isinstance(data, dict) else {"text": text}
