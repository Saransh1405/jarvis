"""Call one tool on a remote MCP server (Streamable HTTP). Only what Jarvis needs: start a session, call a tool."""

import hashlib
import json
import logging
from typing import Any

import httpx

logger = logging.getLogger(__name__)

PROTOCOL = "2025-06-18"
MAX_BYTES = 5_000_000
MAX_SESSIONS = 500


class McpError(Exception):
    """maybe_done = the call was sent and no answer came, so it may have gone through."""

    def __init__(self, message: str, *, status: int = 0, maybe_done: bool = False) -> None:
        super().__init__(message)
        self.status = status
        self.maybe_done = maybe_done


class McpClient:
    def __init__(self, http: httpx.AsyncClient) -> None:
        self._http = http
        self._sessions: dict[str, dict[str, str]] = {}  # hash of server and token -> headers the session needs

    async def call(self, url: str, token: str, tool: str, args: dict[str, Any], headers: dict[str, str] | None = None) -> dict[str, Any]:
        """The tool's result, which may itself say isError. Raises McpError."""
        return await self._ask(url, token, "tools/call", {"name": tool, "arguments": args}, headers)

    async def tools(self, url: str, token: str, headers: dict[str, str] | None = None) -> list[dict[str, Any]]:
        found: list[dict[str, Any]] = []
        cursor = None
        for _page in range(20):
            answer = await self._ask(url, token, "tools/list", {"cursor": cursor} if cursor else {}, headers)
            found += [t for t in answer.get("tools") or [] if isinstance(t, dict)]
            if not (cursor := answer.get("nextCursor")):
                break
        return found

    async def _ask(self, url: str, token: str, method: str, params: dict[str, Any], headers: dict[str, str] | None) -> dict[str, Any]:
        base = {**(headers or {}), **({"Authorization": f"Bearer {token}"} if token else {}), "Accept": "application/json, text/event-stream"}
        key = hashlib.sha256(f"{url}\n{token}".encode()).hexdigest()
        known = key in self._sessions
        for _attempt in range(2):
            if key not in self._sessions:
                session = await self._open(url, base)
                if len(self._sessions) >= MAX_SESSIONS:
                    self._sessions.clear()
                self._sessions[key] = session
            try:
                message = {"jsonrpc": "2.0", "id": 2, "method": method, "params": params}
                answer, _ = await self._send(url, {**base, **self._sessions[key]}, message)
                return answer
            except McpError as exc:
                self._sessions.pop(key, None)
                # The server forgot an old session, so it never ran the call. With a new one, the 404 is the answer.
                if exc.status != 404 or not known:
                    raise
                known = False
        raise McpError("no session")

    async def _open(self, url: str, base: dict[str, str]) -> dict[str, str]:
        hello = {
            "jsonrpc": "2.0", "id": 1, "method": "initialize",
            "params": {"protocolVersion": PROTOCOL, "capabilities": {}, "clientInfo": {"name": "jarvis", "version": "1.0"}},
        }
        try:
            answer, headers = await self._send(url, base, hello)
            session = {"MCP-Protocol-Version": str(answer.get("protocolVersion") or PROTOCOL)}
            if headers.get("mcp-session-id"):
                session["Mcp-Session-Id"] = headers["mcp-session-id"]
            await self._send(url, {**base, **session}, {"jsonrpc": "2.0", "method": "notifications/initialized"})
        except McpError as exc:
            raise McpError(str(exc), status=exc.status) from exc  # nothing was asked for yet, so nothing can have happened
        return session

    async def _send(self, url: str, headers: dict[str, str], message: dict[str, Any]) -> tuple[dict[str, Any], httpx.Headers]:
        wanted = message.get("id")
        try:
            async with self._http.stream("POST", url, headers=headers, json=message) as resp:
                if not resp.is_success:
                    raise McpError(f"HTTP {resp.status_code}", status=resp.status_code, maybe_done=resp.status_code >= 500)
                if wanted is None:
                    return {}, resp.headers
                events = resp.headers.get("content-type", "").startswith("text/event-stream")
                answer = await (_from_events(resp, wanted) if events else _whole(resp))
                headers_back = resp.headers
        except (httpx.ConnectError, httpx.ConnectTimeout, httpx.PoolTimeout) as exc:
            raise McpError(type(exc).__name__) from exc
        except httpx.HTTPError as exc:
            raise McpError(type(exc).__name__, maybe_done=True) from exc
        if answer is None:
            raise McpError("no answer", maybe_done=True)
        if isinstance(answer.get("error"), dict):
            raise McpError(str(answer["error"].get("message") or "error")[:300])
        result = answer.get("result")
        if not isinstance(result, dict):
            raise McpError("unreadable answer", maybe_done=True)
        return result, headers_back


def _parse(text: str) -> dict[str, Any] | None:
    try:
        data = json.loads(text)
    except ValueError:
        return None
    return data if isinstance(data, dict) else None


async def _whole(resp: httpx.Response) -> dict[str, Any] | None:
    body = bytearray()
    async for chunk in resp.aiter_bytes():
        body += chunk
        if len(body) > MAX_BYTES:
            raise McpError("the answer is too long")
    return _parse(body.decode("utf-8", "replace"))


async def _from_events(resp: httpx.Response, wanted: Any) -> dict[str, Any] | None:
    """Servers may send progress first. Only the message with our id is the answer."""
    data: list[str] = []
    size = 0
    async for line in resp.aiter_lines():
        size += len(line)
        if size > MAX_BYTES:
            raise McpError("the answer is too long")
        if line.startswith("data:"):
            data.append(line[5:].removeprefix(" "))
        elif not line and data:
            message, data = _parse("\n".join(data)), []
            if message is not None and message.get("id") == wanted and "method" not in message:
                return message
    message = _parse("\n".join(data)) if data else None
    return message if message is not None and message.get("id") == wanted else None
