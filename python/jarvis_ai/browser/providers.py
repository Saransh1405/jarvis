"""Where browsers run. To switch company, add a class with these methods."""

import asyncio
import logging
from dataclasses import dataclass

import httpx

logger = logging.getLogger(__name__)


class BrowserError(Exception):
    """Something went wrong in the browser. Worded so the bot can pass it on."""


class _ProfileProblem(BrowserError):
    def __init__(self, code: str) -> None:
        super().__init__("The browser couldn’t start. Try again in a few minutes.")
        self.code = code


@dataclass(frozen=True)
class Remote:
    id: str
    cdp_url: str  # holds a token for the session, so never log or store it
    view_url: str | None = None  # the live screen; also holds a token, and only its owner may get it
    profile_id: str | None = None  # saved cookies and logins, ready once this session is released


class SteelProvider:
    """steel.dev, billed per second while a session is open."""

    def __init__(self, api_key: str, *, base_url: str = "https://api.steel.dev", transport=None) -> None:
        self._http = httpx.AsyncClient(
            base_url=base_url, headers={"steel-api-key": api_key}, timeout=60, transport=transport
        )

    async def start(self, seconds: int, idle_seconds: int, profile_id: str | None = None) -> Remote:
        body = {
            "timeout": seconds * 1000,
            "inactivityTimeout": idle_seconds * 1000,
            "blockAds": True,
            "recording": False,  # pages may show private details; don't keep videos of them
            "solveCaptcha": False,
            "useProxy": False,
            "persistProfile": True,
        }
        data = await self._create(body, profile_id)
        try:
            return self._remote(data)
        except (KeyError, TypeError):
            logger.error("steel returned a session without an id or address")
            raise BrowserError("The browser couldn’t start. Try again in a few minutes.") from None

    async def find(self, remote_id: str) -> Remote | None:
        """None once it has closed."""
        data = await self._call("GET", f"/v1/sessions/{remote_id}")
        if data.get("status") != "live" or not data.get("websocketUrl"):
            return None
        return self._remote(data)

    @staticmethod
    def _remote(data: dict) -> Remote:
        view, profile = data.get("debugUrl"), data.get("profileId")
        return Remote(str(data["id"]), str(data["websocketUrl"]), str(view) if view else None, str(profile) if profile else None)

    async def _create(self, body: dict, profile_id: str | None) -> dict:
        """Start from the saved profile. One that is lost or broken must not lock the user out, so then start fresh."""
        if profile_id is None:
            return await self._call("POST", "/v1/sessions", json=body)
        for wait in (3, 5, 0):  # the last session's logins may still be saving
            try:
                return await self._call("POST", "/v1/sessions", json={**body, "profileId": profile_id})
            except _ProfileProblem as exc:
                if exc.code != "profile_not_ready":
                    break
                await asyncio.sleep(wait)
        logger.warning("a saved browser profile could not be used; starting with a new one")
        return await self._call("POST", "/v1/sessions", json=body)

    async def stop(self, remote_id: str) -> None:
        await self._call("POST", f"/v1/sessions/{remote_id}/release")

    async def aclose(self) -> None:
        await self._http.aclose()

    async def _call(self, method: str, path: str, **options) -> dict:
        try:
            response = await self._http.request(method, path, **options)
            if response.is_success:
                return response.json()
        except (httpx.HTTPError, ValueError) as exc:
            logger.error("steel %s failed error=%s", method, type(exc).__name__)
            raise BrowserError("The browser service isn’t answering. Try again in a few minutes.") from None
        code = limit = ""
        try:
            answer = response.json()
            code = str(answer.get("code") or "")
            if code == "session_timeout_exceeded":  # its message names the plan's limit
                limit = str(answer.get("message") or "")[:200]
        except (ValueError, AttributeError):
            pass
        logger.error("steel %s failed status=%s code=%s %s", method, response.status_code, code or "-", limit)
        if code.startswith("profile_"):
            raise _ProfileProblem(code)
        if response.status_code == 429:
            raise BrowserError("Every browser is busy right now. Try again in a few minutes.")
        raise BrowserError("The browser couldn’t start. Try again in a few minutes.")


class LocalProvider:
    """A Chrome on this machine started with --remote-debugging-port. For development only."""

    def __init__(self, cdp_url: str) -> None:
        self._url = cdp_url

    async def start(self, seconds: int, idle_seconds: int, profile_id: str | None = None) -> Remote:
        return Remote("local", self._url)

    async def find(self, remote_id: str) -> Remote | None:
        return Remote("local", self._url)

    async def stop(self, remote_id: str) -> None:
        return None

    async def aclose(self) -> None:
        return None
