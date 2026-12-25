"""Telegram's Bot API (core.telegram.org/bots/api, 10.5; read 2026-12-26) for Amplychat's one bot
(C-239).

The token is part of every address, so an address is never logged or shown: PlatformHttp logs the
method's name only, the httpx loggers are quiet, and Sentry's scrubber masks ``/bot<token>``.
"""

from __future__ import annotations

import hashlib
from typing import Any

import httpx

from socialhood.platforms.base import MediaDownload
from socialhood.platforms.errors import PlatformError
from socialhood.platforms.http import PlatformHttp
from socialhood.settings import Settings

API = "https://api.telegram.org"
MEDIA_TIMEOUT = httpx.Timeout(60.0, connect=5.0)
NOT_CONFIGURED = "Telegram is not configured."
# Everything the bot asks for: its own chats (Start, the Connect button) and the business chats.
ALLOWED_UPDATES = [
    "message",
    "callback_query",
    "business_connection",
    "business_message",
    "edited_business_message",
    "deleted_business_messages",
]


def bot_token(settings: Settings) -> str | None:
    return settings.telegram_bot_token.get_secret_value() if settings.telegram_bot_token else None


def webhook_secret(settings: Settings) -> str | None:
    """What Telegram sends back in X-Telegram-Bot-Api-Secret-Token. Made from the bot token, so
    there is one secret to set and a new token changes both."""
    token = bot_token(settings)
    return hashlib.sha256(f"webhook:{token}".encode()).hexdigest() if token else None


def map_telegram_error(status: int, body: Any, headers: dict[str, str]) -> PlatformError:
    """``{"ok": false, "error_code", "description", "parameters": {"retry_after"}}`` as ours."""
    body = body if isinstance(body, dict) else {}
    text = str(body.get("description") or f"HTTP {status}")
    parameters = body.get("parameters")
    wait = parameters.get("retry_after") if isinstance(parameters, dict) else None

    def build(code: str, **kw: Any) -> PlatformError:
        return PlatformError(code, platform_code=str(status), message=text, **kw)

    if status == 429:
        return build("platform_rate_limited", retry_after_s=float(wait) if wait else None)
    if status in (401, 404):  # our token or address is wrong: nothing the member can fix
        return build("platform_unavailable", retryable=False)
    if status >= 500:
        return build("platform_unavailable")
    reason = text.upper().replace(" ", "_")
    if "BUSINESS_PEER_USAGE_MISSING" in reason:  # they haven't written in the last 24 hours
        return build("reply_window_closed")
    if "BUSINESS_CONNECTION" in reason:
        return build("account_needs_reconnect")
    if status == 403 or "PEER_INVALID" in reason or "CHAT_NOT_FOUND" in reason:
        return build("recipient_unavailable")
    return build("platform_rejected")


class BotApi:
    def __init__(self, client: httpx.AsyncClient, settings: Settings) -> None:
        token = bot_token(settings)
        if token is None:
            raise PlatformError("platform_unavailable", retryable=False, message=NOT_CONFIGURED)
        self._token = token
        self.client = client
        self.http = PlatformHttp(client, "telegram", mapper=map_telegram_error)

    async def call(self, method: str, **params: Any) -> Any:
        """One method; the answer's ``result``. Parameters that are None are left out."""
        body = await self.http.request(
            "POST",
            f"{API}/bot{self._token}/{method}",
            endpoint=method,
            json={k: v for k, v in params.items() if v is not None},
        )
        return body.get("result") if isinstance(body, dict) else None

    async def download(self, file_id: str) -> MediaDownload:
        """The bytes of a file a customer sent. Telegram refuses bots files over 20 MB."""
        found = await self.call("getFile", file_id=file_id)
        path = found.get("file_path") if isinstance(found, dict) else None
        if not path:
            raise PlatformError("platform_rejected", message="Telegram returned no file")
        try:
            response = await self.client.get(
                f"{API}/file/bot{self._token}/{path}", timeout=MEDIA_TIMEOUT
            )
        except httpx.HTTPError as error:
            raise PlatformError(
                "platform_unavailable", message="Telegram did not send the file"
            ) from error
        if response.status_code >= 400:
            raise map_telegram_error(response.status_code, None, {})
        return MediaDownload(response.content, response.headers.get("content-type"))
