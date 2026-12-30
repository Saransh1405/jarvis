"""Encryption for the vault, and hiding its secrets in text."""

import base64
import hashlib
import html
import json
import os
from urllib.parse import quote, quote_plus

from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives.ciphers.aead import AESGCM

HIDDEN = "[hidden]"
SHORTEST = 4  # hiding shorter text would garble pages, and it is no secret anyway


class SealError(Exception):
    """The saved secret can't be opened: another key, or the row was changed."""


def _b64(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).decode()


class Sealer:
    """AES-256-GCM. keys = one or more, separated by commas. The first one encrypts, all of them can open."""

    def __init__(self, keys: str) -> None:
        self._keys: dict[str, AESGCM] = {}
        for text in filter(None, (k.strip() for k in keys.split(","))):
            raw = base64.urlsafe_b64decode(text)
            if len(raw) != 32:
                raise ValueError("a vault key must be 32 url-safe base64-encoded bytes")
            self._keys[hashlib.sha256(b"jarvis-vault" + raw).hexdigest()[:8]] = AESGCM(raw)
        if not self._keys:
            raise ValueError("no vault key")
        self._first = next(iter(self._keys))

    def seal(self, values: dict[str, str], place: list[str]) -> str:
        """place = what the secret belongs to. It opens only with exactly the same place."""
        nonce = os.urandom(12)
        box = self._keys[self._first].encrypt(nonce, json.dumps(values).encode(), json.dumps(place).encode())
        return f"1.{self._first}.{_b64(nonce + box)}"

    def open(self, sealed: str, place: list[str]) -> dict[str, str]:
        try:
            version, key_id, text = sealed.split(".")
            data = base64.urlsafe_b64decode(text)
            if version != "1":
                raise ValueError
            return json.loads(self._keys[key_id].decrypt(data[:12], data[12:], json.dumps(place).encode()))
        except (ValueError, KeyError, InvalidTag):
            raise SealError("This can’t be opened any more. Save it again on the Logins page.") from None


def hide(text: str, secrets: list[str]) -> str:
    """Take secrets out of text, also as they look inside an address, JSON or HTML."""
    forms: set[str] = set()
    for secret in secrets:
        for form in {secret, " ".join(secret.split())}:
            if len(form) < SHORTEST:
                continue
            raw = base64.b64encode(form.encode()).decode()
            forms |= {form, quote(form, safe=""), quote(form), quote_plus(form), json.dumps(form)[1:-1],
                      json.dumps(form, ensure_ascii=False)[1:-1], html.escape(form), raw, raw.rstrip("=")}
    for form in sorted(forms, key=len, reverse=True):
        text = text.replace(form, HIDDEN)
    return text


__all__ = ["HIDDEN", "SealError", "Sealer", "hide"]
