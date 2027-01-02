"""HTTP for addresses a user or their app chose: https only, public addresses only, no redirects followed, and a limit on the size."""

from collections.abc import AsyncIterator

import httpx

from jarvis_ai.web.page import WebError, resolve_public

MAX_BYTES = 5_000_000


class _Capped(httpx.AsyncByteStream):
    def __init__(self, inner) -> None:
        self._inner = inner

    async def __aiter__(self) -> AsyncIterator[bytes]:
        size = 0
        async for chunk in self._inner:
            size += len(chunk)
            if size > MAX_BYTES:
                raise httpx.ReadError("the answer is too long")
            yield chunk

    async def aclose(self) -> None:
        await self._inner.aclose()


class PublicOnly(httpx.AsyncBaseTransport):
    def __init__(self, inner: httpx.AsyncBaseTransport | None = None, resolve=resolve_public) -> None:
        # No connection is kept: one made for a host could be reused for another at the same address.
        self._inner = inner or httpx.AsyncHTTPTransport(limits=httpx.Limits(max_keepalive_connections=0))
        self._resolve = resolve

    async def handle_async_request(self, request: httpx.Request) -> httpx.Response:
        url = request.url
        if url.scheme != "https":
            raise httpx.ConnectError("only https addresses are allowed", request=request)
        try:
            address = await self._resolve(url.host, url.port or 443)
        except WebError as exc:
            raise httpx.ConnectError(str(exc), request=request) from None
        # Connect to the address that was checked, so a second DNS answer can't point somewhere private.
        request.extensions = {**request.extensions, "sni_hostname": url.raw_host.decode("ascii")}
        request.url = url.copy_with(host=address)
        request.headers["Accept-Encoding"] = "identity"  # so the size limit counts what we would hold
        try:
            response = await self._inner.handle_async_request(request)
        finally:
            request.url = url
        if response.headers.get("content-encoding", "identity").lower() != "identity":
            await response.aclose()
            raise httpx.ReadError("the answer is compressed, which we didn’t ask for", request=request)
        response.stream = _Capped(response.stream)
        return response

    async def aclose(self) -> None:
        await self._inner.aclose()


def client(transport: httpx.AsyncBaseTransport | None = None) -> httpx.AsyncClient:
    return httpx.AsyncClient(transport=transport or PublicOnly(), follow_redirects=False, trust_env=False, timeout=30)
