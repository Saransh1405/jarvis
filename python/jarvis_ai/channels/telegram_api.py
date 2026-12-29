"""Telegram Bot API client and the outbound adapter."""

import asyncio
import logging
from typing import Any

import httpx

from jarvis_ai.channels.base import (
    ChannelCapabilities,
    OutboundMessage,
    SendResult,
    UserChannel,
)
from jarvis_ai.channels.render import render_telegram_html, split_telegram_messages
from jarvis_ai.files.look import FileError

logger = logging.getLogger(__name__)


class TelegramAPIError(Exception):
    def __init__(self, status_code: int, description: str, retry_after: float | None = None) -> None:
        super().__init__(description)
        self.status_code = status_code
        self.description = description
        self.retry_after = retry_after


class HttpxTelegramClient:
    def __init__(self, token: str, client: httpx.AsyncClient | None = None) -> None:
        self._base = f"https://api.telegram.org/bot{token}"
        self._client = client or httpx.AsyncClient(timeout=20)
        self._owns_client = client is None

    async def aclose(self) -> None:
        if self._owns_client:
            await self._client.aclose()

    async def call(self, method: str, payload: dict[str, Any], files: dict[str, Any] | None = None) -> dict[str, Any]:
        body = {"data": payload, "files": files, "timeout": 120} if files else {"json": payload}
        response = await self._client.post(f"{self._base}/{method}", **body)
        data: dict[str, Any]
        try:
            data = response.json()
        except Exception:
            data = {}
        if response.status_code == 429 or data.get("ok") is False and data.get("error_code") == 429:
            retry_after = None
            params = data.get("parameters") or {}
            if isinstance(params, dict) and params.get("retry_after") is not None:
                retry_after = float(params["retry_after"])
            raise TelegramAPIError(429, str(data.get("description") or "rate limited"), retry_after)
        if response.status_code >= 400 or data.get("ok") is False:
            code = int(data.get("error_code") or response.status_code)
            raise TelegramAPIError(code, str(data.get("description") or response.text))
        result = data.get("result")
        return result if isinstance(result, dict) else {"result": result}


    async def download(self, file_id: str, most: int) -> bytes | None:
        """A file someone sent. None when it is over `most` bytes or can't be fetched."""
        try:
            path = (await self.call("getFile", {"file_id": file_id})).get("file_path")
            data = bytearray()
            async with self._client.stream("GET", f"{self._base.replace('/bot', '/file/bot', 1)}/{path}") as res:
                if res.status_code != 200:
                    return None
                async for part in res.aiter_bytes():
                    data += part
                    if len(data) > most:
                        return None
            return bytes(data)
        except (TelegramAPIError, httpx.HTTPError) as exc:  # the address holds our token, so only the kind is logged
            logger.info("telegram download failed: %s", type(exc).__name__)
            return None


def _send_result_from_error(exc: TelegramAPIError) -> SendResult:
    description = exc.description.lower()
    blocked = exc.status_code == 403 and "blocked" in description
    return SendResult(
        ok=False,
        blocked=blocked,
        retry_after=exc.retry_after,
        error=exc.description,
    )


# Telegram opens links to build previews, before the user taps them. A link written by a model
# that was tricked by a web page could carry private details, so nothing may open it on its own.
_NO_PREVIEW = {"is_disabled": True}


class TelegramAdapter:
    name = "telegram"
    capabilities = ChannelCapabilities(
        max_len=4096,
        supports_buttons=True,
        supports_edit=True,
        supports_markdown=False,
    )

    def __init__(self, client: HttpxTelegramClient, files=None) -> None:
        self._client = client
        self._files = files

    async def send(self, user_channel: UserChannel | None, msg: OutboundMessage) -> SendResult:
        if user_channel is None:
            return SendResult(ok=False, error="telegram channel missing")
        text = msg.text or ""
        if msg.format == "rich":
            rendered = render_telegram_html(text)
            parse_mode = "HTML"
        else:
            rendered = text
            parse_mode = None
        chunks = split_telegram_messages(rendered)
        last_id: int | None = None
        for index, chunk in enumerate(chunks):
            payload: dict[str, Any] = {
                "chat_id": user_channel.external_id,
                "text": chunk or " ",
                "link_preview_options": _NO_PREVIEW,
            }
            if parse_mode:
                payload["parse_mode"] = parse_mode
            if index == len(chunks) - 1 and msg.buttons:
                payload["reply_markup"] = {"inline_keyboard": _keyboard(msg)}
            result = await self._post("sendMessage", payload)
            if not result.ok:
                return result
            last_id = result.message_id
        await self.send_files(user_channel, msg.files)
        return SendResult(ok=True, message_id=last_id)

    async def send_files(self, user_channel: UserChannel, files: list[dict[str, Any]]) -> None:
        """Files Jarvis made. One that can't be sent is still in the app, so say so."""
        for ref in files if self._files is not None else ():
            if ref.get("waiting"):  # a video that is still being made: the worker sends it
                continue
            try:
                file, data = await self._files.read(user_channel.user_id, ref["id"])
                kind = "video" if file.mime == "video/mp4" else "document"  # a video plays in the chat
                sent = await self._post(f"send{kind.title()}", {"chat_id": user_channel.external_id}, {kind: (file.name, data, file.mime)})
            except (FileError, LookupError, httpx.HTTPError) as exc:  # an address in the message would hold our token
                logger.warning("could not send a file to telegram: %s", type(exc).__name__)
                sent = SendResult(ok=False)
            if not sent.ok:
                text = f"I couldn’t send “{ref['name']}” here. It’s in Jarvis, under Files."
                await self._post("sendMessage", {"chat_id": user_channel.external_id, "text": text})

    async def edit_message(
        self,
        chat_id: str,
        message_id: int,
        text: str,
        *,
        rich: bool = True,
    ) -> SendResult:
        rendered = render_telegram_html(text) if rich else text
        chunks = split_telegram_messages(rendered)
        payload: dict[str, Any] = {
            "chat_id": chat_id,
            "message_id": message_id,
            "text": chunks[0],
            "link_preview_options": _NO_PREVIEW,
            "reply_markup": {"inline_keyboard": []},
        }
        if rich:
            payload["parse_mode"] = "HTML"
        return await self._post("editMessageText", payload)

    async def answer_callback(self, callback_id: str, text: str | None = None) -> None:
        payload: dict[str, Any] = {"callback_query_id": callback_id}
        if text:
            payload["text"] = text[:180]
        await self._post("answerCallbackQuery", payload)

    async def download(self, file_id: str, most: int) -> bytes | None:
        return await self._client.download(file_id, most)

    async def send_typing(self, chat_id: str) -> None:
        await self._post("sendChatAction", {"chat_id": chat_id, "action": "typing"})

    async def _post(self, method: str, payload: dict[str, Any], files: dict[str, Any] | None = None) -> SendResult:
        try:
            result = await self._client.call(method, payload, **({"files": files} if files else {}))
        except TelegramAPIError as exc:
            if exc.status_code == 429 and exc.retry_after:
                await asyncio.sleep(min(exc.retry_after, 30))
                try:
                    result = await self._client.call(method, payload, **({"files": files} if files else {}))
                except TelegramAPIError as retry_exc:
                    return _send_result_from_error(retry_exc)
            else:
                logger.info("telegram %s failed status=%s", method, exc.status_code)
                return _send_result_from_error(exc)
        message_id = result.get("message_id")
        return SendResult(ok=True, message_id=int(message_id) if isinstance(message_id, int) else None)


def _keyboard(msg: OutboundMessage) -> list[list[dict[str, str]]]:
    rows: list[list[dict[str, str]]] = []
    for row in msg.buttons or []:
        rows.append(
            [{"text": button.text, "callback_data": button.callback_data[:64]} for button in row]
        )
    return rows
