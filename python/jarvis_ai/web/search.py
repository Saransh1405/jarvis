"""Search providers. Each turns a query into a short list of results."""

import asyncio
import time
from dataclasses import dataclass
from typing import Any
from urllib.parse import urlsplit

import httpx


RECENT = ("day", "week", "month", "year")
TRY_LATER = "Try again in a few minutes."  # ends every message about search itself failing
GAP = 2.0  # seconds between searches: search engines turn away a server that asks too fast
RETRY_AFTER = 5.0


class WebError(Exception):
    """A search or page problem, worded so it can be shown to the user."""


@dataclass(frozen=True)
class SearchResult:
    title: str
    url: str
    snippet: str = ""
    date: str = ""


def _results(rows: Any, url_key: str, snippet_key: str, date_key: str, limit: int) -> list[SearchResult]:
    found = []
    for row in rows if isinstance(rows, list) else []:
        url = str(row.get(url_key) or "")
        if url.startswith(("https://", "http://")) and urlsplit(url).hostname:
            found.append(
                SearchResult(
                    title=" ".join(str(row.get("title") or url).split())[:200],
                    url=url,
                    snippet=" ".join(str(row.get(snippet_key) or "").split())[:400],
                    date=str(row.get(date_key) or "")[:40],
                )
            )
    return found[:limit]


class SearxngSearch:
    """Your own SearXNG server. Needs `json` under search.formats in its settings.yml."""

    def __init__(self, base_url: str, client: httpx.AsyncClient) -> None:
        self._url = base_url.rstrip("/") + "/search"
        self._client = client
        self._turn = asyncio.Lock()
        self._last = float("-inf")

    async def search(self, query: str, limit: int, recent: str | None = None) -> list[SearchResult]:
        try:
            return await self._ask(query, limit, recent)
        except WebError:
            await asyncio.sleep(RETRY_AFTER)
            return await self._ask(query, limit, recent)

    async def _ask(self, query: str, limit: int, recent: str | None) -> list[SearchResult]:
        async with self._turn:
            await asyncio.sleep(max(0.0, self._last + GAP - time.monotonic()))
            self._last = time.monotonic()
        response = await self._client.get(self._url, params={"q": query, "format": "json", "language": "en", **({"time_range": recent} if recent else {})})
        response.raise_for_status()
        data = response.json()
        results = _results(data.get("results"), "url", "content", "publishedDate", limit)
        if not results and data.get("unresponsive_engines"):
            raise WebError(f"Web search isn’t getting answers right now. {TRY_LATER}")
        return results


class SerperSearch:
    """Google results through serper.dev."""

    def __init__(self, api_key: str, client: httpx.AsyncClient, url: str = "https://google.serper.dev/search") -> None:
        self._key = api_key
        self._client = client
        self._url = url

    async def search(self, query: str, limit: int, recent: str | None = None) -> list[SearchResult]:
        response = await self._client.post(self._url, json={"q": query, **({"tbs": f"qdr:{recent[0]}"} if recent else {})}, headers={"X-API-KEY": self._key})
        response.raise_for_status()
        return _results(response.json().get("organic"), "link", "snippet", "date", limit)
