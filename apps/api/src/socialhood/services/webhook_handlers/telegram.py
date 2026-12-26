"""Telegram events (C-239): the bot's own chat and connections go to services/telegram_connect,
a business's chats to services/ingest like every platform's."""

from __future__ import annotations

from typing import Any

from sqlalchemy.ext.asyncio import AsyncSession

from socialhood.db.tenancy import workspace_scope
from socialhood.jobs.runtime import runtime
from socialhood.models.connections import SocialAccount
from socialhood.models.platform import WebhookEvent
from socialhood.observability.logging import get_logger
from socialhood.platforms.deps import PlatformDeps, deps_from
from socialhood.platforms.errors import PlatformError
from socialhood.platforms.events import InboundEvent
from socialhood.platforms.telegram.client import BotApi
from socialhood.platforms.telegram.parse import message_ref, parse_event, parse_tap
from socialhood.platforms.telegram.webhooks import BUTTON, CONNECTION, START, TAP
from socialhood.repositories import inbox
from socialhood.repositories import social_accounts as accounts
from socialhood.services import ingest, telegram_connect
from socialhood.services.webhook_handlers import Outcome
from socialhood.webhooks.routing import resolve_telegram_connection

log = get_logger(__name__)


def platform_deps() -> PlatformDeps:
    rt = runtime()
    return deps_from(rt.http, rt.settings)


def _connected(acct: SocialAccount | None) -> Outcome:
    if acct is None:
        return Outcome("ignored", "nothing connected")
    return Outcome("processed", workspace_id=acct.workspace_id)


async def _tap(
    session: AsyncSession, acct: SocialAccount, payload: dict[str, Any]
) -> list[InboundEvent]:
    """The option a customer pressed, read from our own message it sits under. Nothing when we
    don't have that message or it has no such option."""
    query = payload["query"]
    deps = platform_deps()
    try:
        await BotApi(deps.http, deps.settings).call(
            "answerCallbackQuery", callback_query_id=query["id"]
        )  # stops the button's spinner
    except PlatformError as error:
        log.info("telegram_answer_failed", error_code=error.code)
    pressed = query["message"]
    ref = message_ref(pressed["chat"]["id"], pressed.get("message_id"))
    sent = await inbox.find_message_by_platform_id(session, acct.id, ref)
    options = (sent.quick_replies if sent else None) or []
    place = str(query.get("data") or "")
    if not place.isdecimal() or int(place) >= len(options):
        return []
    option = options[int(place)]
    return [parse_tap(payload, str(option["title"]), str(option["payload"]))]


async def handle(session: AsyncSession, event: WebhookEvent) -> Outcome:
    payload = event.payload
    if event.event_type in (START, BUTTON, CONNECTION):
        # shortcut: the bot's few connect messages are sent while the event's row is locked; move
        # them to a job if connects ever become frequent.
        deps, redis = platform_deps(), runtime().redis
        if event.event_type == CONNECTION:
            return _connected(
                await telegram_connect.on_connection(session, redis, deps, payload["connection"])
            )
        user_id = str(payload["user_id"])
        if event.event_type == START:
            reason = await telegram_connect.on_start(redis, deps, user_id, payload.get("token"))
            return Outcome("ignored", reason) if reason else Outcome("processed")
        return _connected(
            await telegram_connect.on_button(
                session,
                redis,
                deps,
                user_id=user_id,
                query_id=str(payload["query_id"]),
                data=payload["data"],
            )
        )
    routed = await resolve_telegram_connection(session, event.platform_account_id or "")
    if routed is None:
        return Outcome("ignored", "unknown or disconnected account")
    with workspace_scope(routed.workspace_id):
        acct = await accounts.get(session, routed.account_id)
        if acct is None:
            return Outcome("ignored", "unknown or disconnected account")
        if event.event_type == TAP:
            events = await _tap(session, acct, payload)
        else:
            events = parse_event(payload)
        outcome = await ingest.ingest(session, acct, events)
        if outcome.ignored and not outcome.changed:
            return Outcome("ignored", "; ".join(outcome.ignored), routed.workspace_id)
        return Outcome("processed", workspace_id=routed.workspace_id)
