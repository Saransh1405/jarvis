"""A request to a service with the user's own API key. The key is added here, and taken out of whatever comes back."""

import asyncio
import base64
import json
import re
from typing import Any

import httpx

from jarvis_ai.vault.seal import hide
from jarvis_ai.vault.service import Vault, VaultError, host_of
from jarvis_ai.vault.store import Item
from jarvis_ai.web.page import resolve_public
from jarvis_ai.web.search import WebError

MAX_BYTES = 1_000_000
MAX_TEXT = 12_000
TIMEOUT_SECONDS = 30
CHANGES = ("POST", "PUT", "PATCH", "DELETE")


def check(vault: Vault, method: str, url: Any, params: Any, body: Any) -> tuple[str, httpx.URL]:
    """The website and the full address. Raises VaultError for anything the key may not go to."""
    if method not in ("GET", *CHANGES):
        raise VaultError(f"method must be one of: {', '.join(CHANGES)}.")
    text = str(url or "").strip()
    host = host_of(text, private_ok=vault.private_ok)
    if not host:
        raise VaultError("url must be a full public address that starts with https.")
    if params is not None and not isinstance(params, dict):
        raise VaultError("params must be an object, such as {\"q\": \"Pune\"}.")
    if body is not None and not isinstance(body, (dict, list)):
        raise VaultError("body must be a JSON object or list.")
    try:
        full = httpx.URL(text).copy_merge_params({k: v if isinstance(v, (str, int, float, bool)) else json.dumps(v) for k, v in (params or {}).items()})
    except (httpx.InvalidURL, TypeError, ValueError):
        raise VaultError("That address isn’t valid.") from None
    return host, full.copy_with(fragment=None)


def _with_key(item: Item, username: str, key: str, url: httpx.URL) -> tuple[httpx.URL, dict[str, str], list[str]]:
    """The address and headers with the key in them, and what to hide in the answer."""
    if item.send == "query":
        return url.copy_set_param(item.field, key), {}, [key]
    if item.send == "basic":
        pair = f"{username}:{key}"
        return url, {"Authorization": f"Basic {base64.b64encode(pair.encode()).decode()}"}, [key, pair]
    if item.send == "header":
        return url, {item.field: key}, [key, key.split()[-1]]  # "Token abc": the service may repeat only abc
    return url, {"Authorization": f"Bearer {key}"}, [key]


async def call(vault: Vault, item: Item, method: str, url: Any, params: Any = None, body: Any = None, *, task_id: str | None = None, transport=None) -> str:
    host, target = check(vault, method, url, params, body)
    if host != item.host:
        raise VaultError(f"“{item.name}” only works with {item.host}, not {host}.")
    if item.send == "query" and item.field in target.params:
        raise VaultError(f"Leave out {item.field}. Our server adds the key.")
    secret = await vault.take(item, task_id)
    target, headers, secrets = _with_key(item, secret.username, secret.value, target)
    extensions, port = {}, target.port or (443 if target.scheme == "https" else 80)
    headers |= {"Accept": "application/json, text/*;q=0.8", "User-Agent": "Jarvis/1.0", "Host": target.netloc.decode("ascii")}
    try:
        if not vault.private_ok:
            # Connect to the address that was checked, so a second DNS answer can't point somewhere private.
            extensions = {"sni_hostname": target.raw_host.decode("ascii")}
            target = target.copy_with(host=await resolve_public(target.host, port))
        # Redirects are not followed: they would take the key to another address.
        async with asyncio.timeout(TIMEOUT_SECONDS), httpx.AsyncClient(follow_redirects=False, trust_env=False, transport=transport) as client:
            async with client.stream(method, target, headers=headers, json=body, extensions=extensions) as response:
                data = b""
                async for chunk in response.aiter_bytes():
                    data += chunk
                    if len(data) > MAX_BYTES:
                        data = data[:MAX_BYTES]
                        break
    except WebError:
        raise VaultError(f"{item.host} couldn’t be found, or isn’t a public website.") from None
    except (httpx.HTTPError, httpx.InvalidURL, TimeoutError, UnicodeError, ValueError):  # these can hold the address with the key in it
        unsure = " It may still have gone through, so check before trying again." if method != "GET" else ""
        raise VaultError(f"{item.host} didn’t answer.{unsure}") from None
    said, text = _answer(response, data)
    text = hide(text, secrets)  # before it is cut, so no half of the key is left at the end
    if len(text) > MAX_TEXT:
        said += f"\n[Cut off after {MAX_TEXT:,} of {len(text):,} characters. Ask the service for less, such as fewer results.]"
    return f"{said}\n{text[:MAX_TEXT]}".rstrip()


def _answer(response: httpx.Response, data: bytes) -> tuple[str, str]:
    """What to say about it, and what it says."""
    code = response.status_code
    said = f"Status {code}"
    if response.is_redirect:
        return f"{said}: it wants to send this to another address, which isn’t allowed with a key. Use the final address from the service’s documentation.", ""
    if code in (401, 403):
        said += ". The service refused the key. It may be wrong, ended or not allowed to do this"
    kind = response.headers.get("content-type", "").split(";")[0].strip().lower()
    if not data:
        return f"{said}. The answer is empty.", ""
    if kind and not re.search(r"^text/|json|xml|javascript|x-www-form", kind):
        return f"{said}. The answer is a file ({kind}), which can’t be read here.", ""
    try:
        text = data.decode(response.charset_encoding or "utf-8", errors="replace")
    except LookupError:
        text = data.decode("utf-8", errors="replace")
    try:
        text = json.dumps(json.loads(text), ensure_ascii=False, separators=(",", ":"))  # without the spaces, more fits
    except ValueError:
        pass
    return said, text


__all__ = ["CHANGES", "call", "check"]
