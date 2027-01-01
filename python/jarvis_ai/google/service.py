"""Connect a Google account (OAuth code flow with PKCE) and call Google APIs as that user."""

import base64
import hashlib
import json
import logging
import secrets
import time
from datetime import datetime, timedelta, timezone
from typing import Any
from urllib.parse import urlencode

import httpx
from cryptography.fernet import Fernet, InvalidToken

from jarvis_ai.google.store import GoogleConnection, OAuthState

logger = logging.getLogger(__name__)

AUTH_URL = "https://accounts.google.com/o/oauth2/v2/auth"
TOKEN_URL = "https://oauth2.googleapis.com/token"
REVOKE_URL = "https://oauth2.googleapis.com/revoke"

CALENDAR = "https://www.googleapis.com/auth/calendar.events"
GMAIL_READ = "https://www.googleapis.com/auth/gmail.readonly"
GMAIL_SEND = "https://www.googleapis.com/auth/gmail.send"
DRIVE_FILE = "https://www.googleapis.com/auth/drive.file"  # only the files the user picks, see drive.py

SERVICE_SCOPES: dict[str, tuple[str, ...]] = {
    "calendar": (CALENDAR,),
    "gmail": (GMAIL_READ, GMAIL_SEND),
}
_SCOPE_NAMES = {
    CALENDAR: "Google Calendar",
    GMAIL_READ: "Gmail",
    GMAIL_SEND: "sending from Gmail",
    DRIVE_FILE: "your Google files",
}

STATE_TTL = timedelta(minutes=10)
RECONNECT = "Google access has ended. Reconnect Google in Apps."
UPLOAD_SECONDS = 120  # an email with files
UNSURE = "Google didn’t answer, so this may or may not have gone through. Check in Google before trying again."


class GoogleError(Exception):
    """A Google problem, worded so it can be shown to the user."""


class GoogleService:
    def __init__(
        self,
        store,
        *,
        client_id: str,
        client_secret: str,
        redirect_uri: str,
        encryption_key: str,
        http: httpx.AsyncClient | None = None,
        agent: bool = False,
    ) -> None:
        self.agent = agent  # Gmail and Calendar go through Google's agent servers, see google/mcp.py
        self._store = store
        self._client_id = client_id
        self._client_secret = client_secret
        self._redirect_uri = redirect_uri
        self._fernet = Fernet(encryption_key)
        self._http = http or httpx.AsyncClient(timeout=15)
        # user_id -> (refresh_token_enc it came from, access token, monotonic expiry)
        self._access: dict[str, tuple[str, str, float]] = {}

    async def aclose(self) -> None:
        await self._http.aclose()

    # ---------- connecting ----------

    async def status(self, user_id: str) -> dict[str, Any]:
        conn = await self._store.get(user_id)
        scopes = conn.scopes if conn else ()
        return {
            "configured": True,
            "status": conn.status if conn else None,
            "email": conn.email if conn else None,
            "calendar": CALENDAR in scopes,
            "gmail": GMAIL_READ in scopes,
            "gmail_send": GMAIL_SEND in scopes,
        }

    async def start(self, user_id: str, service: str) -> str:
        """The Google consent page for one service. Earlier grants are kept."""
        state = secrets.token_urlsafe(32)
        verifier = secrets.token_urlsafe(64)
        await self._store.add_state(
            OAuthState(
                state_hash=_sha256_hex(state),
                user_id=user_id,
                service=service,
                code_verifier=verifier,
                expires_at=datetime.now(timezone.utc) + STATE_TTL,
            )
        )
        challenge = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest())
        params = {
            "client_id": self._client_id,
            "redirect_uri": self._redirect_uri,
            "response_type": "code",
            "scope": " ".join(("openid", "email", *SERVICE_SCOPES[service])),
            "access_type": "offline",
            "prompt": "consent",
            "include_granted_scopes": "true",
            "state": state,
            "code_challenge": challenge.rstrip(b"=").decode(),
            "code_challenge_method": "S256",
        }
        conn = await self._store.get(user_id)
        if conn is not None:
            params["login_hint"] = conn.email
        return f"{AUTH_URL}?{urlencode(params)}"

    async def finish(self, user_id: str, code: str, state: str) -> dict[str, Any]:
        saved = await self._store.take_state(_sha256_hex(state), user_id)
        if saved is None:
            raise GoogleError("That sign-in link has expired. Start again from Apps.")
        tokens = await self._token_request(
            {
                "grant_type": "authorization_code",
                "code": code,
                "code_verifier": saved.code_verifier,
                "redirect_uri": self._redirect_uri,
            }
        )
        if tokens is None:
            raise GoogleError("Google didn’t accept that sign-in. Start again from Apps.")
        refresh_token = tokens.get("refresh_token")
        claims = _id_token_claims(tokens.get("id_token"))
        if not refresh_token or not claims.get("sub"):
            raise GoogleError("Google didn’t send lasting access. Start again from Apps.")

        granted = set(str(tokens.get("scope") or "").split())
        scopes = tuple(s for s in _SCOPE_NAMES if s in granted)
        current = await self._store.get(user_id)
        if current is not None and current.status == "active" and current.google_sub != claims["sub"]:
            await self._revoke(refresh_token)
            raise GoogleError(f"You’re already connected as {current.email}. Disconnect it first to switch accounts.")
        if scopes:
            await self._store.save(
                GoogleConnection(
                    user_id=user_id,
                    google_sub=claims["sub"],
                    email=str(claims.get("email") or "your Google account"),
                    scopes=scopes,
                    refresh_token_enc=self._fernet.encrypt(refresh_token.encode()).decode(),
                )
            )
        read_scope = SERVICE_SCOPES[saved.service][0]
        if read_scope not in scopes:
            raise GoogleError(
                f"Google didn’t give access to {_SCOPE_NAMES[read_scope]}. "
                "Connect again and tick its box on Google’s page."
            )
        return await self.status(user_id)

    async def disconnect(self, user_id: str) -> bool:
        """Forget the connection. Returns whether Google confirmed the access is withdrawn."""
        conn = await self._store.get(user_id)
        if conn is None:
            return True
        revoked = conn.status == "expired"
        if not revoked:
            try:
                revoked = await self._revoke(self._decrypt(conn))
            except GoogleError:
                revoked = False
        await self._store.delete(user_id)
        self._access.pop(user_id, None)
        return revoked

    # ---------- calling Google ----------

    async def request(
        self,
        user_id: str,
        scope: str,
        method: str,
        url: str,
        *,
        params: Any = None,
        json_body: dict[str, Any] | None = None,
        upload: tuple[str, bytes] | None = None,
    ) -> dict[str, Any]:
        """upload = a body that is not JSON, as (content type, bytes)."""
        body = {"json": json_body} if upload is None else {"content": upload[1], "timeout": UPLOAD_SECONDS}
        kind = {} if upload is None else {"Content-Type": upload[0]}
        conn = await self._allowed(user_id, scope)

        for attempt in range(2):
            token = await self._access_token(conn)
            try:
                resp = await self._http.request(
                    method,
                    url,
                    params=params,
                    headers={"Authorization": f"Bearer {token}", **kind},
                    **body,
                )
            except httpx.HTTPError as exc:
                logger.warning("google request failed: %s", type(exc).__name__)
                if method == "GET":
                    raise GoogleError("Couldn’t reach Google. Try again in a moment.") from exc
                raise GoogleError(UNSURE) from exc
            if resp.status_code != 401:
                break
            self._access.pop(user_id, None)  # stale or withdrawn: refresh once, then give up
        if resp.is_success:
            return resp.json() if resp.content else {}
        raise GoogleError(_api_error(resp))

    async def _allowed(self, user_id: str, scope: str) -> GoogleConnection:
        conn = await self._store.get(user_id)
        if conn is None:
            raise GoogleError(f"{_SCOPE_NAMES[scope]} isn’t connected. Connect Google in Apps.")
        if conn.status != "active":
            raise GoogleError(RECONNECT)
        if scope not in conn.scopes:
            raise GoogleError(f"I don’t have access to {_SCOPE_NAMES[scope]}. Connect it in Apps.")
        return conn

    async def post(self, user_id: str, scope: str, url: str, body: dict[str, Any], headers: dict[str, str], *, writes: bool, timeout: float = 60) -> httpx.Response:
        """One request to a Google agent server as this user, see google/mcp.py."""
        conn = await self._allowed(user_id, scope)
        for attempt in range(2):
            token = await self._access_token(conn)
            try:
                resp = await self._http.post(url, json=body, headers={**headers, "Authorization": f"Bearer {token}"}, timeout=timeout)
            except httpx.HTTPError as exc:
                logger.warning("google agent request failed: %s", type(exc).__name__)
                raise GoogleError(UNSURE if writes else "Couldn’t reach Google. Try again in a moment.") from exc
            if resp.status_code != 401:
                break
            self._access.pop(user_id, None)
        return resp

    async def _access_token(self, conn: GoogleConnection) -> str:
        cached = self._access.get(conn.user_id)
        if cached and cached[0] == conn.refresh_token_enc and cached[2] > time.monotonic():
            return cached[1]
        tokens = await self._token_request(
            {"grant_type": "refresh_token", "refresh_token": self._decrypt(conn)}
        )
        if tokens is None:
            await self._store.mark_expired(conn.user_id, conn.refresh_token_enc)
            raise GoogleError(RECONNECT)
        token = str(tokens["access_token"])
        expiry = time.monotonic() + int(tokens.get("expires_in") or 3600) - 60
        self._access[conn.user_id] = (conn.refresh_token_enc, token, expiry)
        return token

    async def _token_request(self, data: dict[str, str]) -> dict[str, Any] | None:
        """None means Google says this grant is no good (invalid_grant)."""
        try:
            resp = await self._http.post(
                TOKEN_URL,
                data={**data, "client_id": self._client_id, "client_secret": self._client_secret},
            )
        except httpx.HTTPError as exc:
            raise GoogleError("Couldn’t reach Google. Try again in a moment.") from exc
        if resp.is_success:
            return resp.json()
        error = _json(resp).get("error")
        logger.warning("google token request failed status=%s error=%s", resp.status_code, error)
        if error == "invalid_grant":
            return None
        raise GoogleError("Google rejected Jarvis’s app settings. Check the Google client ID, secret and redirect URI.")

    async def _revoke(self, token: str) -> bool:
        try:
            resp = await self._http.post(REVOKE_URL, data={"token": token})
        except httpx.HTTPError:
            return False
        return resp.is_success or _json(resp).get("error") == "invalid_token"

    def _decrypt(self, conn: GoogleConnection) -> str:
        try:
            return self._fernet.decrypt(conn.refresh_token_enc.encode()).decode()
        except InvalidToken as exc:
            logger.error("cannot decrypt google token user_id=%s; was TOKEN_ENCRYPTION_KEY changed?", conn.user_id)
            raise GoogleError("I can’t read the saved Google access. Disconnect Google in Apps, then connect it again.") from exc


def _sha256_hex(value: str) -> str:
    return hashlib.sha256(value.encode()).hexdigest()


def _id_token_claims(id_token: Any) -> dict[str, Any]:
    """The token came straight from Google over TLS, so its signature needs no separate check."""
    try:
        payload = str(id_token).split(".")[1]
        claims = json.loads(base64.urlsafe_b64decode(payload + "=" * (-len(payload) % 4)))
    except (IndexError, ValueError):
        return {}
    return claims if isinstance(claims, dict) else {}


def _json(resp: httpx.Response) -> dict[str, Any]:
    try:
        data = resp.json()
    except ValueError:
        return {}
    return data if isinstance(data, dict) else {}


def _api_error(resp: httpx.Response) -> str:
    error = _json(resp).get("error")
    detail = error if isinstance(error, dict) else {}
    message = str(detail.get("message") or "")
    logger.warning("google api error status=%s message=%s", resp.status_code, message[:300])
    if resp.status_code == 401:
        return RECONNECT
    if resp.status_code == 403 and ("has not been used" in message or "is disabled" in message):
        return "This Google API is turned off for Jarvis’s Google Cloud project. Enable it in Google Cloud."
    if resp.status_code == 403:
        return "Google refused that. Reconnect Google in Apps if it keeps happening."
    if resp.status_code == 404:
        return "Google couldn’t find that item."
    if resp.status_code == 429:
        return "Google is limiting requests. Try again in a minute."
    if resp.status_code >= 500:
        return "Google had a problem. Check in Google before trying a send or an invite again."
    return f"Google didn’t accept that: {message[:200] or resp.status_code}"
