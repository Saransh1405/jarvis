"""Where file contents are kept. Private: nothing opens without a link that soon stops working.

Cloudflare R2 for a live server (docs/Files_Setup.md), a folder for development. Both have the same methods.
"""

import asyncio
import hashlib
import hmac
import logging
import secrets
import shutil
import time
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import quote, urlsplit

import httpx

logger = logging.getLogger(__name__)

LINK_SECONDS = 600


class StorageError(Exception):
    """Storage didn't do what was asked. Never holds a link, since a link opens the file."""


def disposition(name: str) -> str:
    """Show it in the browser, and save it under its own name."""
    return f"inline; filename*=UTF-8''{quote(name, safe='')}"


def presign(
    method: str, url: str, key_id: str, secret: str, *, seconds: int, headers: dict[str, str] | None = None,
    now: datetime | None = None, region: str = "auto",
) -> str:
    """A link signed the way S3 asks (AWS Signature Version 4). headers = ones the sender must send exactly."""
    at = (now or datetime.now(timezone.utc)).strftime("%Y%m%dT%H%M%SZ")
    where = urlsplit(url)
    signed = {"host": where.netloc} | {k.lower(): v for k, v in (headers or {}).items()}
    names = ";".join(sorted(signed))
    scope = f"{at[:8]}/{region}/s3/aws4_request"
    query = "&".join(
        f"{quote(k, safe='')}={quote(v, safe='')}"
        for k, v in sorted({
            "X-Amz-Algorithm": "AWS4-HMAC-SHA256",
            "X-Amz-Credential": f"{key_id}/{scope}",
            "X-Amz-Date": at,
            "X-Amz-Expires": str(seconds),
            "X-Amz-SignedHeaders": names,
        }.items())
    )
    lines = "".join(f"{k}:{signed[k].strip()}\n" for k in sorted(signed))
    asked = f"{method}\n{where.path}\n{query}\n{lines}\n{names}\nUNSIGNED-PAYLOAD"
    to_sign = f"AWS4-HMAC-SHA256\n{at}\n{scope}\n{hashlib.sha256(asked.encode()).hexdigest()}"
    key = f"AWS4{secret}".encode()
    for part in (at[:8], region, "s3", "aws4_request"):
        key = hmac.digest(key, part.encode(), "sha256")
    return f"{url}?{query}&X-Amz-Signature={hmac.new(key, to_sign.encode(), 'sha256').hexdigest()}"


class R2Storage:
    def __init__(self, endpoint: str, key_id: str, secret: str, bucket: str, client: httpx.AsyncClient | None = None) -> None:
        where = urlsplit(endpoint)  # Cloudflare also shows this address with the bucket's name after it
        self._base = f"{where.scheme}://{where.netloc}/{bucket}"
        self._key_id, self._secret = key_id, secret
        self._client = client or httpx.AsyncClient(timeout=httpx.Timeout(10, read=60, write=60))

    def _sign(self, method: str, key: str, headers: dict[str, str] | None = None) -> str:
        return presign(method, f"{self._base}/{key}", self._key_id, self._secret, seconds=LINK_SECONDS, headers=headers)

    def upload_link(self, key: str, name: str, mime: str, size: int) -> dict:
        """What the browser needs to send the file itself. Its length is signed too, but the browser sets that header."""
        headers = {"Content-Type": mime, "Content-Disposition": disposition(name)}
        return {"url": self._sign("PUT", key, headers | {"Content-Length": str(size)}), "headers": headers}

    def link(self, key: str) -> str:
        return self._sign("GET", key)

    async def _call(self, method: str, key: str, headers: dict[str, str] | None = None, content: bytes | None = None) -> httpx.Response:
        try:
            res = await self._client.request(method, self._sign(method, key, headers), headers=headers, content=content)
        except httpx.HTTPError as exc:
            raise StorageError(f"storage {method} failed: {type(exc).__name__}") from None
        if res.status_code >= 400 and res.status_code != 404:
            raise StorageError(f"storage {method} answered {res.status_code}")
        return res

    async def size(self, key: str) -> int | None:
        """None when it isn't there."""
        res = await self._call("HEAD", key)
        return None if res.status_code == 404 else int(res.headers.get("content-length", 0))

    async def read(self, key: str) -> bytes:
        res = await self._call("GET", key)
        if res.status_code == 404:
            raise StorageError("the file is not in storage")
        return res.content

    async def copy_to(self, key: str, path: Path) -> None:
        """Without holding all of it in memory."""
        try:
            async with self._client.stream("GET", self._sign("GET", key)) as res:
                if res.status_code != 200:
                    raise StorageError(f"storage GET answered {res.status_code}")
                with path.open("wb") as out:
                    async for some in res.aiter_bytes(1 << 20):
                        await asyncio.to_thread(out.write, some)
        except httpx.HTTPError as exc:
            raise StorageError(f"storage GET failed: {type(exc).__name__}") from None

    async def write(self, key: str, name: str, mime: str, data: bytes) -> None:
        res = await self._call("PUT", key, {"Content-Type": mime, "Content-Disposition": disposition(name)}, data)
        if res.status_code == 404:
            raise StorageError("the storage bucket does not exist")

    async def delete(self, key: str) -> None:
        await self._call("DELETE", key)

    async def aclose(self) -> None:
        await self._client.aclose()


class LocalStorage:
    """A folder on this computer, for development. files/routes.py answers its links."""

    def __init__(self, folder: str, url: str) -> None:
        self._folder = Path(folder)
        self._url = url.rstrip("/")
        self._links: dict[str, dict] = {}

    def _link(self, method: str, key: str, **about) -> str:
        now = time.monotonic()
        self._links = {k: v for k, v in self._links.items() if v["until"] > now}
        token = secrets.token_urlsafe(24)
        self._links[token] = {"method": method, "key": key, "until": now + LINK_SECONDS, **about}
        return f"{self._url}/api/v1/files/local/{token}"

    def opened(self, token: str, method: str) -> dict | None:
        found = self._links.get(token)
        return found if found and found["method"] == method and found["until"] > time.monotonic() else None

    def upload_link(self, key: str, name: str, mime: str, size: int) -> dict:
        headers = {"Content-Type": mime, "Content-Disposition": disposition(name)}
        return {"url": self._link("PUT", key, name=name, size=size, headers=headers), "headers": headers}

    def link(self, key: str) -> str:
        return self._link("GET", key)

    async def size(self, key: str) -> int | None:
        path = self._folder / key
        return path.stat().st_size if path.is_file() else None

    async def read(self, key: str) -> bytes:
        try:
            return await asyncio.to_thread((self._folder / key).read_bytes)
        except OSError:
            raise StorageError("the file is not in storage") from None

    async def copy_to(self, key: str, path: Path) -> None:
        try:
            await asyncio.to_thread(shutil.copyfile, self._folder / key, path)
        except OSError:
            raise StorageError("the file is not in storage") from None

    async def write(self, key: str, name: str, mime: str, data: bytes) -> None:
        def put() -> None:
            self._folder.mkdir(parents=True, exist_ok=True)
            (self._folder / f"{key}.about").write_text(f"{mime}\n{disposition(name)}", encoding="utf-8")
            (self._folder / key).write_bytes(data)

        await asyncio.to_thread(put)

    async def about(self, key: str) -> tuple[str, str]:
        """(its type, its Content-Disposition)"""
        mime, _, shown = (self._folder / f"{key}.about").read_text(encoding="utf-8").partition("\n")
        return mime, shown

    async def delete(self, key: str) -> None:
        for name in (key, f"{key}.about"):
            (self._folder / name).unlink(missing_ok=True)

    async def aclose(self) -> None:
        pass


def build_storage(settings):
    """None = files are off."""
    if settings.file_storage == "local":
        return LocalStorage(settings.files_local_dir, settings.files_local_url)
    if settings.file_storage == "r2":
        needed = {
            "R2_ENDPOINT": settings.r2_endpoint, "R2_ACCESS_KEY_ID": settings.r2_access_key_id,
            "R2_SECRET_ACCESS_KEY": settings.r2_secret_access_key, "R2_BUCKET": settings.r2_bucket,
        }
        if missing := [name for name, value in needed.items() if not value.strip()]:
            logger.error("files are off: %s not set", ", ".join(missing))
            return None
        if not settings.r2_endpoint.strip().startswith("https://"):
            logger.error("files are off: R2_ENDPOINT must start with https://")
            return None
        return R2Storage(*(value.strip() for value in needed.values()))
    return None
