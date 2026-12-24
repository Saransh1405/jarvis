"""Where browsers run. To switch company, add a class with these three methods."""

import logging
from dataclasses import dataclass

import httpx

logger = logging.getLogger(__name__)


class BrowserError(Exception):
    """Something went wrong in the browser. Worded so the bot can pass it on."""


@dataclass(frozen=True)
class Remote:
    id: str
    cdp_url: str  # holds a token for the session, so never log or store it


class SteelProvider:
    """steel.dev, billed per second while a session is open."""

    def __init__(self, api_key: str, *, base_url: str = "https://api.steel.dev", transport=None) -> None:
        self._http = httpx.AsyncClient(
            base_url=base_url, headers={"steel-api-key": api_key}, timeout=60, transport=transport
        )

    async def start(self, seconds: int, idle_seconds: int) -> Remote:
        body = {
            "timeout": seconds * 1000,
            "inactivityTimeout": idle_seconds * 1000,
            "blockAds": True,
            "recording": False,  # pages may show private details; don't keep videos of them
            "solveCaptcha": False,
            "useProxy": False,
        }
        data = await self._call("POST", "/v1/sessions", json=body)
        try:
            return Remote(str(data["id"]), str(data["websocketUrl"]))
        except (KeyError, TypeError):
            logger.error("steel returned a session without an id or address")
            raise BrowserError("The browser couldn’t start. Try again in a few minutes.") from None

    async def find(self, remote_id: str) -> Remote | None:
        """None once it has closed."""
        data = await self._call("GET", f"/v1/sessions/{remote_id}")
        if data.get("status") != "live" or not data.get("websocketUrl"):
            return None
        return Remote(remote_id, str(data["websocketUrl"]))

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
        code = ""
        try:
            code = str(response.json().get("code") or "")
        except (ValueError, AttributeError):
            pass
        logger.error("steel %s failed status=%s code=%s", method, response.status_code, code or "-")
        if response.status_code == 429:
            raise BrowserError("Every browser is busy right now. Try again in a few minutes.")
        raise BrowserError("The browser couldn’t start. Try again in a few minutes.")


class LocalProvider:
    """A Chrome on this machine started with --remote-debugging-port. For development only."""

    def __init__(self, cdp_url: str) -> None:
        self._url = cdp_url

    async def start(self, seconds: int, idle_seconds: int) -> Remote:
        return Remote("local", self._url)

    async def find(self, remote_id: str) -> Remote | None:
        return Remote("local", self._url)

    async def stop(self, remote_id: str) -> None:
        return None

    async def aclose(self) -> None:
        return None
