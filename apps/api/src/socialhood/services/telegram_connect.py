"""Connecting a business's Telegram chats (C-239) through Amplychat's one bot. There is nothing to
copy: the business adds the bot in Telegram, under Settings > Telegram Business > Chatbots.

Only where the operator switched Telegram on (TELEGRAM_WORKSPACES): elsewhere 404.

1. ``start`` keeps a one-time token for an hour and returns the bot's ``?start=<token>`` address.
2. Start in Telegram (``on_start``): the bot names the workspace, says that its team will read and
   answer the chats and that the AI may read them, and asks. Whoever holds the address could be
   someone else than the member who made it, so nothing is linked before they press Connect
   (``on_button``). That press is also the permission Telegram's developer terms (5.4) want before
   a message may reach an AI provider.
3. The business adds the bot; Telegram sends the connection (``on_connection``) and the account is
   connected. When it was added before step 1, its id is known already and step 2 connects it.

Turning the bot off in Telegram disconnects the account here.
"""

from __future__ import annotations

import json
import secrets
import uuid
from datetime import UTC, datetime, timedelta
from typing import Any

import segno
from redis.asyncio import Redis
from sqlalchemy.ext.asyncio import AsyncSession

from socialhood.billing.plans import current_plan
from socialhood.db.tenancy import workspace_scope
from socialhood.errors import ApiError
from socialhood.models.connections import AccountStatus, Platform, SocialAccount
from socialhood.models.identity import Workspace
from socialhood.observability.logging import get_logger
from socialhood.platforms.deps import PlatformDeps
from socialhood.platforms.errors import PlatformError
from socialhood.platforms.switches import telegram_enabled
from socialhood.platforms.telegram.adapter import CAN_REPLY
from socialhood.platforms.telegram.client import NOT_CONFIGURED, BotApi, bot_token
from socialhood.repositories import social_accounts as accounts
from socialhood.repositories import workspaces
from socialhood.schemas.telegram import TelegramConnectStart
from socialhood.services.connections import (
    IN_USE,
    _at_capacity,
    _check_capacity,
    _quota_error,
    _upsert,
    mark_disconnected_by_platform,
)
from socialhood.webhooks.routing import resolve_account

log = get_logger(__name__)

START_TTL_S = 3600
CONNECT, CANCEL = "connect:", "cancel:"

UNAVAILABLE = "Telegram didn't respond. Try again."
BOT_NOT_READY = "Telegram connections aren't ready yet. Try again later."
EXPIRED = (
    "This link was already used or has expired. To connect again, open Connections in Amplychat "
    "and add Telegram."
)
HELP = (
    "I bring your Telegram chats into your Amplychat inbox.\n\n"
    "To begin, open Amplychat, go to Connections, choose Add account and then Telegram."
)
ASK = (
    "Connect your Telegram chats to the Amplychat workspace “{workspace}”?\n\n"
    "• People in that workspace will read and answer the chats you choose to share. Replies are "
    "sent in your name.\n"
    "• Amplychat's AI provider (Amazon Bedrock) may read these messages to sort chats, summarise "
    "them and draft replies. The AI doesn't answer anyone until the workspace turns that on.\n"
    "• You can stop at any time in Telegram or in Amplychat.\n\n"
    "Privacy: {privacy}\n\n"
    "Only continue if you started this yourself in Amplychat."
)
PERMISSIONS = (
    "turn on Reply to Messages, Mark Messages as Read and Delete Sent Messages. Leave Manage "
    "Profile, Manage Gifts and Stars, and Manage Stories off: I don't need them."
)
NEXT = (
    "Last step: add me to your account.\n\n"
    "1. In Telegram, open Settings, then Telegram Business, then Chatbots.\n"
    "2. Enter @{bot} and choose which chats I can access.\n"
    "3. Under Bot permissions, {permissions}\n\n"
    "I'll write here when you're connected."
)
SETTINGS = "tg://settings/business"  # core.telegram.org/api/links; there is no link to Chatbots
CANCELED = "Nothing was connected."
CONNECTED = "Connected. New messages now appear in the “{workspace}” inbox in Amplychat."
NO_REPLY = (
    "\n\nI can read your chats but not answer them yet. In Settings > Telegram Business > "
    f"Chatbots, under Bot permissions, {PERMISSIONS}"
)
STOPPED = "Your Telegram chats are no longer connected to Amplychat."


def _start_key(token: str) -> str:
    return f"telegram:start:{token}"


def _link_key(user_id: str) -> str:
    """The workspace this Telegram user agreed to connect, until the bot is added."""
    return f"telegram:link:{user_id}"


def _connection_key(user_id: str) -> str:
    """The id of the connection this Telegram user has with our bot, connected here or not.
    shortcut: kept in Redis only; if it is lost, a business that added the bot before pressing
    Connect has to add it again. Store it in a table if that happens."""
    return f"telegram:connection:{user_id}"


def require_enabled(deps: PlatformDeps, workspace_id: uuid.UUID, slug: str) -> None:
    """404 where Telegram isn't switched on, as if the route didn't exist."""
    if not telegram_enabled(deps.settings, workspace_id, slug):
        raise ApiError("not_found")


async def start(
    session: AsyncSession,
    redis: Redis,
    deps: PlatformDeps,
    *,
    workspace: Workspace,
    user_id: uuid.UUID,
    plan: str,
) -> TelegramConnectStart:
    if bot_token(deps.settings) is None:
        raise ApiError("service_unavailable", NOT_CONFIGURED)
    await _check_capacity(session, Platform.TELEGRAM, plan)
    try:
        bot = await BotApi(deps.http, deps.settings).call("getMe")
    except PlatformError as error:
        raise ApiError("service_unavailable", UNAVAILABLE) from error
    if not bot.get("can_connect_to_business"):
        log.error("telegram_bot_not_ready", detail="turn on business mode in @BotFather")
        raise ApiError("service_unavailable", BOT_NOT_READY)
    token = secrets.token_urlsafe(32)  # 43 of the 64 characters Telegram allows
    held = {
        "workspace_id": str(workspace.id),
        "workspace": workspace.name,
        "user_id": str(user_id),
        "bot": bot["username"],
    }
    await redis.set(_start_key(token), json.dumps(held), ex=START_TTL_S)
    url = f"https://t.me/{bot['username']}?start={token}"
    return TelegramConnectStart(
        url=url,
        qr=segno.make(url, error="m").svg_data_uri(scale=4, border=2, light="#fff"),
        bot_username=bot["username"],
        expires_at=datetime.now(UTC) + timedelta(seconds=START_TTL_S),
    )


# ---------------------------------------------------------------- what the bot hears (the worker)


async def _say(deps: PlatformDeps, user_id: str, text: str, **more: Any) -> None:
    """A message from the bot in its own chat with this person. Best effort: a chat they closed
    must not undo what was done."""
    try:
        await BotApi(deps.http, deps.settings).call(
            "sendMessage",
            chat_id=int(user_id),
            text=text,
            link_preview_options={"is_disabled": True},
            **more,
        )
    except PlatformError as error:
        log.warning("telegram_bot_message_failed", error_code=error.code)


async def _last_step(deps: PlatformDeps, user_id: str, bot: str) -> None:
    button = {"text": "Open Telegram Business", "url": SETTINGS}
    await _say(
        deps,
        user_id,
        NEXT.format(bot=bot, permissions=PERMISSIONS),
        reply_markup={"inline_keyboard": [[button]]},
    )


async def on_start(redis: Redis, deps: PlatformDeps, user_id: str, token: str | None) -> str | None:
    """Start was pressed. Returns why nothing happens, or None after asking."""
    raw = await redis.get(_start_key(token)) if token else None
    if raw is None:
        if held := await redis.get(_link_key(user_id)):  # agreed already: only the bot is missing
            await _last_step(deps, user_id, json.loads(held)["bot"])
            return "waiting for the bot"
        await _say(deps, user_id, EXPIRED if token else HELP)
        return "expired link" if token else "not a connect link"
    text = ASK.format(
        workspace=json.loads(raw)["workspace"], privacy=f"{deps.settings.web_base_url}/privacy"
    )
    buttons = [
        {"text": "Connect", "callback_data": f"{CONNECT}{token}"},
        {"text": "Cancel", "callback_data": f"{CANCEL}{token}"},
    ]
    await _say(deps, user_id, text, reply_markup={"inline_keyboard": [buttons]})
    return None


async def on_button(
    session: AsyncSession,
    redis: Redis,
    deps: PlatformDeps,
    *,
    user_id: str,
    query_id: str,
    data: str,
) -> SocialAccount | None:
    api = BotApi(deps.http, deps.settings)
    try:
        await api.call("answerCallbackQuery", callback_query_id=query_id)  # stops the spinner
    except PlatformError as error:
        log.info("telegram_answer_failed", error_code=error.code)
    action, _, token = data.partition(":")
    raw = await redis.get(_start_key(token))
    if f"{action}:" != CONNECT:
        # Also after Connect, while the bot isn't added yet: they changed their mind.
        dropped = await redis.delete(_start_key(token), _link_key(user_id))
        await _say(deps, user_id, CANCELED if dropped else EXPIRED)
        return None
    if raw is None:
        if held := await redis.get(_link_key(user_id)):
            await _last_step(deps, user_id, json.loads(held)["bot"])
        else:
            await _say(deps, user_id, EXPIRED)
        return None
    await redis.set(_link_key(user_id), raw, ex=START_TTL_S)
    connection: dict[str, Any] = {}
    known = await redis.get(_connection_key(user_id))
    if known is not None:  # the bot was added earlier: is it still?
        try:
            connection = await api.call(
                "getBusinessConnection",
                business_connection_id=known,
            )
        except PlatformError as error:
            log.info("telegram_connection_gone", error_code=error.code)
    acct = None
    if connection.get("is_enabled"):
        acct = await on_connection(session, redis, deps, connection)
    else:
        await _last_step(deps, user_id, json.loads(raw)["bot"])
    await redis.delete(_start_key(token))
    return acct


async def on_connection(
    session: AsyncSession, redis: Redis, deps: PlatformDeps, connection: dict[str, Any]
) -> SocialAccount | None:
    """Telegram says the bot was added, its rights changed, or it was removed. A change makes a
    new connection id, so a late "off" for an older id changes nothing."""
    user_id, connection_id = str(connection["user"]["id"]), str(connection["id"])
    routed = await resolve_account(session, Platform.TELEGRAM, user_id)
    if not connection.get("is_enabled"):
        if await redis.get(_connection_key(user_id)) == connection_id:
            await redis.delete(_connection_key(user_id))
        if routed is None:
            return None
        with workspace_scope(routed.workspace_id):
            acct = await accounts.get(session, routed.account_id)
            if acct is None or acct.app_scoped_id != connection_id:
                return None
            await mark_disconnected_by_platform(session, acct)
        await _say(deps, user_id, STOPPED)
        return acct

    await redis.set(_connection_key(user_id), connection_id)
    raw = await redis.get(_link_key(user_id))
    if raw is None and routed is None:
        await _say(deps, user_id, HELP)
        return None
    held = json.loads(raw) if raw is not None else {}
    # Connected already: that workspace keeps it, whoever asks for it now.
    workspace_id = routed.workspace_id if routed else uuid.UUID(held["workspace_id"])
    with workspace_scope(workspace_id):
        try:
            acct = await _connect(session, deps, workspace_id, connection, held.get("user_id"))
        except ApiError as error:  # over the plan's accounts, or being deleted
            log.info("telegram_connect_refused", reason=error.code)
            await _say(deps, user_id, error.detail or CANCELED)
            return None
    if held:
        await redis.delete(_link_key(user_id))
        if held["workspace_id"] != str(workspace_id):
            await _say(deps, user_id, IN_USE)
        else:
            text = CONNECTED.format(workspace=held["workspace"])
            await _say(deps, user_id, text if CAN_REPLY in acct.scopes else text + NO_REPLY)
    return acct


async def _connect(
    session: AsyncSession,
    deps: PlatformDeps,
    workspace_id: uuid.UUID,
    connection: dict[str, Any],
    started_by: str | None,
) -> SocialAccount:
    # A deletion that began meanwhile: nothing may be added to it (T9.6).
    if not await workspaces.is_active(session, workspace_id, lock=True):
        raise ApiError("not_found", CANCELED)
    user = connection["user"]
    user_id, now = str(user["id"]), datetime.now(UTC)
    existing = await accounts.find(session, Platform.TELEGRAM, user_id)
    if existing is None or existing.status == AccountStatus.DISCONNECTED:
        limit = await _at_capacity(session, Platform.TELEGRAM, await current_plan(session))
        if limit is not None:
            raise _quota_error(limit, Platform.TELEGRAM)
    name = " ".join(p for p in (user.get("first_name"), user.get("last_name")) if p)
    rights = connection.get("rights") or {}
    acct = await _upsert(
        session,
        Platform.TELEGRAM,
        user_id,
        {
            "username": user.get("username"),
            "display_name": name or None,
            "app_scoped_id": connection["id"],
            "access_token_enc": deps.cipher.encrypt(connection["id"]),
            "token_expires_at": None,
            "token_refreshed_at": now,
            "scopes": sorted(right for right, given in rights.items() if given is True),
            "status": AccountStatus.ACTIVE,
            "last_error": None,
            "connected_at": now,
            "disconnected_at": None,
            "webhooks_subscribed_at": now,
            **({"connected_by_user_id": uuid.UUID(started_by)} if started_by else {}),
        },
    )
    if acct is None:
        raise ApiError("account_in_use", IN_USE)
    log.info("telegram_connected", account_id=str(acct.id))
    return acct
