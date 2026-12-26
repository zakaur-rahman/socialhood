"""POST /webhooks/telegram (C-239; TR-WH-01…04): Amplychat's one Telegram bot.

Telegram repeats the secret we gave it (``setWebhook``) in a header; it is checked before the body
is read. Anyone can add the bot to their Telegram, so a message from a chat of a business that is
not connected here is dropped, never stored.
"""

from __future__ import annotations

import json
import time

from fastapi import APIRouter, Request, Response

from socialhood.auth.deps import Session
from socialhood.errors import ApiError
from socialhood.models.platform import WebhookProvider
from socialhood.observability.logging import get_logger
from socialhood.platforms.telegram.client import NOT_CONFIGURED, webhook_secret
from socialhood.platforms.telegram.webhooks import CHATS, split_update
from socialhood.security.signatures import same_text
from socialhood.services.webhook_intake import record_delivery, store_and_enqueue
from socialhood.webhooks.routing import resolve_telegram_connection

router = APIRouter(prefix="/webhooks", include_in_schema=False)
log = get_logger(__name__)


@router.post("/telegram")
async def receive(request: Request, session: Session) -> Response:
    secret = webhook_secret(request.app.state.settings)
    if secret is None:
        raise ApiError("service_unavailable", NOT_CONFIGURED)
    redis, minute = request.app.state.redis, int(time.time() // 60)
    if not same_text(secret, request.headers.get("x-telegram-bot-api-secret-token") or ""):
        log.warning("webhook_signature_invalid", provider="telegram")
        await record_delivery(redis, "telegram", ok=False, minute=minute)
        raise ApiError("unauthorized")
    try:
        body = json.loads(await request.body())
    except ValueError:
        body = None
    event = split_update(body) if isinstance(body, dict) else None
    if (
        event is not None
        and event.event_type in CHATS
        and await resolve_telegram_connection(session, event.account_ref) is None
    ):
        event = None
    if event is not None:
        await store_and_enqueue(session, WebhookProvider.TELEGRAM, [event])
    await record_delivery(redis, "telegram", ok=True, minute=minute)
    return Response(status_code=200)
