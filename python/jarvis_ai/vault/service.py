"""Saved logins and API keys: who may use which, and for which website.

The secrets leave this module in two places only: Browsers.sign_in, which types a login into its own website, and
requests.call, which adds a key to a request to its own website. No route and no tool returns them.
"""

import json
import re
from dataclasses import dataclass, field, replace
from urllib.parse import urlsplit
from uuid import uuid4

from jarvis_ai.vault.seal import SealError, Sealer, hide
from jarvis_ai.vault.store import Item, NameTaken
from jarvis_ai.web.page import is_public_ip

MAIN_BOT = "main"
MOST = 1000
MOST_AT_ONCE = 500
LONGEST = 190  # bytes; what fits in one message to the page (browser/page.js)
LONGEST_KEY = 4000
TRIES = 2  # sign-ins with one login in one task, so a wrong password can't lock the account
SENDS = ("bearer", "basic", "header", "query")
SHOWN = 40  # names in the prompt
_FIELD = re.compile(r"[A-Za-z0-9_.-]{1,60}")
_NOT_HEADERS = {"host", "content-length", "transfer-encoding", "connection", "content-type", "accept-encoding"}

ALWAYS = (
    "Never ask for a password or API key in a message, and never repeat one. The user saves them on the Logins page of the web app, "
    "and chooses there which bots may use each."
)


class VaultError(Exception):
    """Worded for the user, and for the bot to pass on."""


@dataclass(frozen=True)
class Secret:
    username: str = field(repr=False)
    value: str = field(repr=False)  # the password, or the key


@dataclass(frozen=True)
class ForBot:
    prompt: str
    hidden: frozenset[str]


def host_of(address: str, *, private_ok: bool = False) -> str:
    """The website an address belongs to, or "" when it isn't one a secret may go to. www is left out."""
    try:
        parts = urlsplit(address.strip())
        host, port = (parts.hostname or "").rstrip("."), parts.port
        host = host.encode("idna").decode().lower()
    except (ValueError, UnicodeError):
        return ""
    if parts.username is not None or not host:
        return ""
    if private_ok and parts.scheme in ("http", "https"):
        return f"{host}:{port}" if port else host
    if parts.scheme != "https" or port not in (None, 443):
        return ""
    try:
        is_public_ip(host)
        return ""  # a bare number is never a website people sign in to
    except ValueError:
        pass
    if "." not in host or host.endswith((".local", ".internal", ".localhost", ".lan", ".home", ".arpa")):
        return ""
    return host.removeprefix("www.")


class Vault:
    def __init__(self, store, sealer: Sealer, *, private_ok: bool = False) -> None:
        self._store = store
        self._sealer = sealer
        self.private_ok = private_ok  # tests and local Chrome only

    # ---------- the user's side ----------

    async def list(self, user_id: str) -> list[dict]:
        """What the Logins page shows. Never a password or a key."""
        found = []
        for item in await self._store.list(user_id):
            try:
                username, broken = self._open(item).username, False
            except SealError:
                username, broken = "", True
            found.append({
                "id": item.id, "kind": item.kind, "name": item.name, "host": item.host, "url": item.url, "username": username,
                "send": item.send, "field": item.field, "bots": list(item.bots), "broken": broken,
                "last_used_at": item.last_used_at.isoformat() if item.last_used_at else None,
            })
        return found

    async def save(
        self, user_id: str, *, kind: str, name: str, address: str, username: str = "", secret: str = "", send: str = "", field: str = "",
        bots: list[str], item_id: str | None = None,
    ) -> None:
        """secret may be empty to keep the saved one, but never when the website changes: that would hand it to another site."""
        rows = await self._store.list(user_id)
        old = next((r for r in rows if r.id == item_id), None)
        if item_id is not None and old is None:
            raise VaultError("This isn’t saved any more. Reload the page.")
        if old is None and len(rows) >= MOST:
            raise VaultError(f"You can save up to {MOST:,} logins and keys. Delete some you don’t use.")
        item = self._make(user_id, old.id if old else str(uuid4()), old.kind if old else kind, name, address, send, field, bots)
        if old is not None:
            item = replace(item, last_used_at=old.last_used_at)
        if not secret:
            if old is None:
                raise VaultError("Enter the password." if item.kind == "login" else "Enter the key.")
            if old.host != item.host:
                raise VaultError(f"This was saved for {old.host}. To use it on {item.host}, enter it again.")
            try:
                secret = self._open(old).value
            except SealError as exc:
                raise VaultError(str(exc)) from None
        await self._write([self._seal(item, username, secret)])

    async def import_json(self, user_id: str, text: str, bots: list[str]) -> dict[str, int]:
        try:
            entries = json.loads(text)
        except ValueError:
            entries = None
        if not isinstance(entries, list) or not all(isinstance(e, dict) for e in entries):
            raise VaultError("Those logins couldn’t be read. Choose the file again.")
        return await self.import_logins(user_id, entries, bots)

    async def import_logins(self, user_id: str, entries: list[dict], bots: list[str]) -> dict[str, int]:
        """Logins from another password manager. The same username on the same website gets the new password."""
        if len(entries) > MOST_AT_ONCE:
            raise VaultError(f"Send up to {MOST_AT_ONCE} logins at once.")
        rows = await self._store.list(user_id)
        known = {}
        for row in rows:
            if row.kind == "login":
                try:
                    known[(row.host, self._open(row).username.lower())] = row
                except SealError:
                    pass
        names = {r.name.lower() for r in rows if r.kind == "login"}
        out: dict[str, Item] = {}
        added = updated = skipped = 0
        for entry in entries:
            try:
                username = str(entry.get("username") or "").strip()
                address = str(entry.get("url") or "")
                name = str(entry.get("name") or "").strip()[:80] or host_of(self._full(address), private_ok=self.private_ok)
                fresh = self._make(user_id, str(uuid4()), "login", name, address, "", "", bots)
                old = known.get((fresh.host, username.lower()))
                if old is not None:
                    item = self._seal(old, username, str(entry.get("password") or ""))
                    updated += old.id not in out
                else:
                    item = self._seal(replace(fresh, name=_free(fresh.name, names)), username, str(entry.get("password") or ""))
                    added += 1
            except VaultError:
                skipped += 1
                continue
            names.add(item.name.lower())
            known[(item.host, username.lower())] = item
            out[item.id] = item
        if len(rows) + added > MOST:
            raise VaultError(f"You can save up to {MOST:,} logins and keys. Choose fewer.")
        if out:
            await self._write(list(out.values()))
        return {"added": added, "updated": updated, "skipped": skipped}

    async def delete(self, user_id: str, ids: list[str]) -> None:
        await self._store.delete(user_id, ids)

    # ---------- the bot's side ----------

    async def for_bot(self, user_id: str | None, scope: str | None, *, browser: bool) -> ForBot:
        """What the model is told, names and websites only, and the tools it has no use for."""
        mine = [i for i in await self._store.list(user_id) if (scope or MAIN_BOT) in i.bots] if user_id else []
        logins, keys = ([i for i in mine if i.kind == kind] for kind in ("login", "key"))
        lines, hidden = [], set()
        if logins and browser:
            lines.append(
                f"Saved logins you may use with browser_sign_in: {_names(logins)}. When a site asks for one of these logins, use that and not "
                "browser_hand_over. Our server fills it in, so you never see the password."
            )
        else:
            hidden.add("browser_sign_in")
        if keys:
            lines.append(
                f"API keys you may use: {_names(keys)}. api_get reads from that service, and api_send changes something there after the "
                "user’s yes. Our server adds the key, so never write one yourself."
            )
        else:
            hidden |= {"api_get", "api_send"}
        return ForBot("\n".join([*lines, ALWAYS]), frozenset(hidden))

    async def find(self, user_id: str, scope: str | None, kind: str, said: str, *, host: str = "") -> Item:
        """By its name or its website. Only what this bot may use."""
        rows = [r for r in await self._store.list(user_id) if r.kind == kind and (not host or r.host == host)]
        mine = [r for r in rows if (scope or MAIN_BOT) in r.bots]
        want = said.strip().lower()
        site = host_of(self._full(want), private_ok=self.private_ok)
        found = [r for r in mine if r.name.lower() == want] or [r for r in mine if site and r.host == site]
        if not found and host and not want:
            found = mine
        if len(found) == 1:
            return found[0]
        what = "login" if kind == "login" else "API key"
        if found:
            raise VaultError(f"There are {len(found)} saved for {found[0].host}. Say which one by name: {_names(found)}.")
        if mine and (host or want):
            raise VaultError(f"You have no saved {what} called that{f' for {host}' if host else ''}. You may use: {_names(mine)}.")
        raise VaultError(
            f"You may not use a saved {what} for {host or said.strip()[:80] or 'this'}. The user can save one, or allow this bot to use it, on the Logins page."
        )

    async def take(self, item: Item, task_id: str | None = None) -> Secret:
        """The secret itself, for the code that uses it. With a task, it counts as a use and is hidden from that task from now on."""
        try:
            secret = self._open(item)
        except SealError as exc:
            raise VaultError(str(exc)) from None
        if item.kind == "login" and task_id and (await self._store.uses_in(item.user_id, task_id)).get(item.id, 0) >= TRIES:
            raise VaultError(
                f"“{item.name}” was already used {TRIES} times in this task. More tries could lock the account, so ask the user to sign in."
            )
        await self._store.used(item, task_id or "")
        return secret

    async def hide(self, user_id: str | None, task_id: str | None, text: str) -> str:
        """Text without any password this task has used."""
        if not user_id or not task_id or not text:
            return text
        used = await self._store.uses_in(user_id, task_id)
        if not used:
            return text
        secrets = []
        for item in await self._store.list(user_id):
            if item.id in used:
                try:
                    secrets.append(self._open(item).value)
                except SealError:
                    pass
        return hide(text, secrets)

    # ---------- helpers ----------

    def _open(self, item: Item) -> Secret:
        found = self._sealer.open(item.sealed, item.place)
        return Secret(found["username"], found["value"])

    def _seal(self, item: Item, username: str, secret: str) -> Item:
        username = username.strip()
        if item.kind == "login":
            if not secret or len(secret.encode()) > LONGEST or len(username.encode()) > LONGEST:
                raise VaultError(f"A username or password can have up to {LONGEST} characters, and the password can’t be empty.")
            if re.search(r"[\r\n\x00]", secret + username):
                raise VaultError("A username or password can’t have a line break in it.")
        else:
            secret = secret.strip()
            if not 4 <= len(secret) <= LONGEST_KEY or not re.fullmatch(r"[\x20-\x7e]+", secret):
                raise VaultError("That doesn’t look like an API key. Copy it again, without line breaks.")
            if not re.fullmatch(r"[\x20-\x39\x3b-\x7e]{0,200}", username):
                raise VaultError("The username can only have plain letters, numbers and signs, and no colon.")
        return replace(item, sealed=self._sealer.seal({"username": username, "value": secret}, item.place))

    @staticmethod
    def _full(address: str) -> str:
        address = address.strip()
        return address if "://" in address else f"https://{address}"

    def _make(self, user_id: str, item_id: str, kind: str, name: str, address: str, send: str, field: str, bots: list[str]) -> Item:
        name = " ".join(name.split())
        if not name or len(name) > 80:
            raise VaultError("Give it a name of up to 80 characters.")
        full = self._full(address)
        host = host_of(full, private_ok=self.private_ok)
        if not host or len(full) > 2000:
            raise VaultError("Enter a public website address that starts with https, such as https://example.com/login.")
        parts = urlsplit(full)
        if kind == "key":
            if send not in SENDS:
                raise VaultError("Choose how the key is sent.")
            field = field.strip() if send in ("header", "query") else ""
            if send in ("header", "query") and (not _FIELD.fullmatch(field) or field.lower() in _NOT_HEADERS):
                raise VaultError("Enter the name the service gives for its key, such as X-API-Key.")
        else:
            send = field = ""
        # The rest of an address can hold one-time codes, so only the page itself is kept.
        url = f"{parts.scheme}://{parts.netloc.lower()}{parts.path or '/'}"
        return Item(item_id, user_id, kind, name, host, url, "", send, field, tuple(dict.fromkeys(b[:100] for b in bots))[:100])

    async def _write(self, items: list[Item]) -> None:
        try:
            await self._store.save(items)
        except NameTaken:
            raise VaultError("You already have one with that name. Choose another name.") from None


def _names(items: list[Item]) -> str:
    more = f", and {len(items) - SHOWN} more. For one that isn’t listed, give the website instead of the name" if len(items) > SHOWN else ""
    return ", ".join(f"“{i.name}” ({i.host})" for i in items[:SHOWN]) + more


def _free(name: str, taken: set[str]) -> str:
    fresh, n = name, 2
    while fresh.lower() in taken:
        fresh, n = f"{name[:74]} {n}", n + 1
    return fresh


__all__ = ["MAIN_BOT", "Secret", "Vault", "VaultError", "host_of"]
