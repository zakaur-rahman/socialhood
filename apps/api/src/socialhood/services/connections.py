"""Connecting, updating and disconnecting social accounts (F-03, F-05, F-16; FR-CON-01…06)."""

from __future__ import annotations

import json
import secrets
import uuid
from datetime import UTC, datetime, timedelta
from typing import Any

from redis.asyncio import Redis
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from socialhood.billing.entitlements import check_new_channel, entitlement_error, quota_error
from socialhood.billing.plans import accounts_key, accounts_limit, entitlement
from socialhood.errors import ApiError
from socialhood.models.connections import AccountStatus, AiMode, Platform, SocialAccount
from socialhood.observability.logging import get_logger
from socialhood.platforms.deps import PlatformDeps
from socialhood.platforms.errors import PlatformError
from socialhood.platforms.facebook import oauth as facebook_oauth
from socialhood.platforms.http import PlatformHttp
from socialhood.platforms.instagram import oauth
from socialhood.platforms.registry import adapter_for
from socialhood.platforms.sandbox.adapter import SANDBOX_PREFIX, is_sandbox
from socialhood.platforms.telegram.adapter import CAN_READ, CAN_REPLY, CAN_UNSEND
from socialhood.platforms.youtube.oauth import SCOPES as YOUTUBE_SCOPES
from socialhood.repositories import social_accounts as accounts
from socialhood.repositories import workspaces
from socialhood.schemas.accounts import SocialAccountOut, SocialAccountPatch
from socialhood.services.automations.definitions import pause_for_account
from socialhood.services.notifications import notify_admins
from socialhood.services.sync import start_initial_sync

log = get_logger(__name__)

STATE_TTL_S = 600
REFRESH_WHEN_LEFT = timedelta(days=20)  # FR-CON-05
REFRESH_MIN_AGE = timedelta(hours=24)  # Instagram refuses to refresh younger tokens
SUBSCRIBE_FAILED = "Couldn't subscribe to messages. Try again."


# ---------------------------------------------------------------- read


def _last_synced(acct: SocialAccount) -> datetime | None:
    """The later of the media sync (posts) and the conversation backfill (services/sync.py)."""
    times = [t for t in (acct.media_synced_at, acct.backfilled_at) if t is not None]
    return max(times) if times else None


def account_out(acct: SocialAccount, deps: PlatformDeps) -> SocialAccountOut:
    try:
        capabilities = sorted(adapter_for(acct, deps).capabilities_for(acct))
    except PlatformError:
        capabilities = []
    live = acct.status != AccountStatus.DISCONNECTED
    return SocialAccountOut.model_validate(
        {
            "id": acct.id,
            "platform": acct.platform,
            "display_name": acct.display_name,
            "username": acct.username,
            "profile_picture_url": acct.profile_picture_url,
            "phone_number": acct.phone_number,
            "status": acct.status,
            "last_error": acct.last_error,
            "ai_mode": acct.ai_mode,
            "ai_analysis_enabled": acct.ai_analysis_enabled,
            "auto_hide_spam": acct.auto_hide_spam,
            "connected_at": acct.connected_at,
            "token_expires_at": acct.token_expires_at,
            "last_synced_at": _last_synced(acct),
            "capabilities": capabilities if live else [],
            "sandbox": is_sandbox(acct),
            "deleting": acct.deletion_requested_at is not None,
            "deletion_due_at": acct.deletion_due_at,
        }
    )


async def get_or_404(session: AsyncSession, account_id: uuid.UUID) -> SocialAccount:
    acct = await accounts.get(session, account_id)
    if acct is None:
        raise ApiError("not_found")
    return acct


# ---------------------------------------------------------------- connect (F-03)


async def _at_capacity(session: AsyncSession, platform: str, plan: str) -> int | None:
    """The plan's limit when the workspace already has that many live accounts, else None. For a
    new channel only: raises the C-172 channel rules first (WhatsApp on a plan without it, the
    plan's channels in total)."""
    await check_new_channel(session, platform, plan)
    limit = accounts_limit(plan, platform)
    if limit is not None and await accounts.count_live(session, platform) >= limit:
        return int(limit)
    return None


def _quota_error(limit: int, platform: str) -> ApiError:
    noun = "account" if limit == 1 else "accounts"
    label = PLATFORM_LABELS.get(platform, platform.capitalize())
    return quota_error(
        accounts_key(platform),
        limit,
        f"Your plan includes {limit} {label} {noun}.",
    )


async def _check_capacity(session: AsyncSession, platform: str, plan: str) -> None:
    """At the start of a connect: refuse early unless an account could be reconnected. The
    callback decides exactly, once it knows which account came back."""
    if await accounts.count_reconnectable(session, platform):
        return
    limit = await _at_capacity(session, platform, plan)
    if limit is not None:
        raise _quota_error(limit, platform)


async def start_instagram_connect(
    session: AsyncSession,
    redis: Redis,
    deps: PlatformDeps,
    *,
    workspace_id: uuid.UUID,
    slug: str,
    user_id: uuid.UUID,
    plan: str,
) -> str:
    """Store a single-use OAuth state (TR-PL-08) and return Instagram's authorize URL."""
    if not deps.settings.ig_app_id or not deps.settings.ig_redirect_uri:
        raise ApiError("service_unavailable", "Instagram connections are not configured.")
    await _check_capacity(session, Platform.INSTAGRAM, plan)
    state = secrets.token_urlsafe(32)
    await redis.set(
        f"oauth:{state}",
        json.dumps(
            {
                "user_id": str(user_id),
                "workspace_id": str(workspace_id),
                "slug": slug,
                "platform": "instagram",
            }
        ),
        ex=STATE_TTL_S,
    )
    return oauth.authorize_url(deps.settings, state)


async def pop_state(redis: Redis, state: str | None) -> dict[str, str] | None:
    """Read and delete the state in one step, so a state works exactly once."""
    if not state:
        return None
    raw = await redis.getdel(f"oauth:{state}")
    return json.loads(raw) if raw else None


# X-1 (login CSRF): the public callback never connects anything. Whoever's browser brings the code
# back may not be the person who started the connect (an attacker can send their authorize link to
# a victim), so the callback parks the code under a one-time nonce, bound to the user and
# workspace from the state, and the signed-in page finishes with POST …/instagram/complete. Only
# the member who started the connect can finish it.

HELD_TTL_S = 600  # Instagram's code lives an hour; the member is sent straight back to the page
CONNECT_EXPIRED = "That connection link expired. Connect Instagram again."
CONNECT_NOT_YOURS = (
    "This Instagram connection was started by someone else, so it wasn't added. To connect your "
    "own account, use Connect Instagram."
)
CONNECT_FAILED = "Instagram didn't respond. Try again."
NOT_PROFESSIONAL = (
    "Only Instagram business and creator accounts can connect. Switch the account type in the "
    "Instagram app, then try again."
)
IN_USE = "This account is connected to another Amplychat workspace. Disconnect it there first."
BEING_DELETED = (
    "This account's data is being deleted. Connect it again once it's gone from this page."
)

# C-214: Delete account and data waits this long before the purge; reconnecting before then
# cancels it and keeps everything. A restore stops this long before the due time, so it never
# meets a purge that has started.
DELETION_GRACE = timedelta(days=15)
# C-242: YouTube wants a channel's data gone within 7 days of a disconnect or a delete request, and
# within 30 days of the access being removed at Google (developer policies III.D.2). One day spare.
YOUTUBE_DELETION_GRACE = timedelta(days=6)
YOUTUBE_LAPSED_AFTER = timedelta(days=29)
RESTORE_MARGIN = timedelta(minutes=10)
NOT_DELETING: dict[str, Any] = {
    "deletion_requested_at": None,
    "deletion_requested_by_user_id": None,
    "deletion_due_at": None,
}


def restorable(acct: SocialAccount, now: datetime) -> bool:
    """A delete still waiting (C-214): reconnecting cancels it."""
    due = acct.deletion_due_at
    return due is not None and now < due - RESTORE_MARGIN


def _held_key(nonce: str) -> str:
    return f"oauth:held:{nonce}"


async def hold_instagram_code(
    redis: Redis, deps: PlatformDeps, state: dict[str, str], code: str
) -> str:
    """Park the code (encrypted, like every platform credential) for the signed-in page; returns
    the nonce the callback hands to the browser."""
    nonce = secrets.token_urlsafe(32)
    held = {
        "user_id": state["user_id"],
        "workspace_id": state["workspace_id"],
        "platform": state.get("platform", "instagram"),  # GR-29: Facebook parks its code too
        "code": deps.cipher.encrypt(code).decode(),
    }
    await redis.set(_held_key(nonce), json.dumps(held), ex=HELD_TTL_S)
    return nonce


async def finish_instagram_connect(
    session: AsyncSession,
    redis: Redis,
    deps: PlatformDeps,
    *,
    nonce: str,
    workspace_id: uuid.UUID,
    user_id: uuid.UUID,
    plan: str,
) -> SocialAccount:
    """POST …/instagram/complete: take the held code (once, whatever happens next) and connect,
    but only for the member and workspace that started it."""
    raw = await redis.getdel(_held_key(nonce))
    if raw is None:
        raise ApiError("not_found", CONNECT_EXPIRED)
    held = json.loads(raw)
    if held.get("platform", "instagram") != "instagram":
        raise ApiError("not_found", CONNECT_EXPIRED)
    if held["user_id"] != str(user_id) or held["workspace_id"] != str(workspace_id):
        log.warning(
            "instagram_connect_refused",
            reason="not_the_starter",
            started_in=held["workspace_id"],
            started_by=held["user_id"],
        )
        raise ApiError("forbidden", CONNECT_NOT_YOURS)
    code = deps.cipher.decrypt(held["code"].encode())
    return await complete_instagram_connect(
        session, deps, workspace_id=workspace_id, code=code, user_id=user_id, plan=plan
    )


async def complete_instagram_connect(
    session: AsyncSession,
    deps: PlatformDeps,
    *,
    workspace_id: uuid.UUID,
    code: str,
    user_id: uuid.UUID,
    plan: str,
) -> SocialAccount:
    """Exchange the code, check the account, store it, subscribe it. Runs in the workspace scope."""
    http = PlatformHttp(deps.http, "instagram")
    try:
        short = await oauth.exchange_code(http, deps.settings, code)
        long = await oauth.long_lived(http, deps.settings, short.access_token)
        profile = await oauth.me(http, deps.settings, long.access_token)
    except PlatformError as error:
        log.warning(
            "instagram_connect_failed", error_code=error.code, platform_code=error.platform_code
        )
        raise ApiError("platform_error", CONNECT_FAILED) from error
    if not profile.is_professional:
        raise ApiError("ig_not_professional", NOT_PROFESSIONAL)
    # A deletion that began after the request was let in: nothing may be added to it (T9.6).
    if not await workspaces.is_active(session, workspace_id, lock=True):
        raise ApiError("not_found")
    existing = await accounts.find(session, Platform.INSTAGRAM, profile.user_id)
    reconnecting = existing is not None and existing.status != AccountStatus.DISCONNECTED
    limit = None if reconnecting else await _at_capacity(session, Platform.INSTAGRAM, plan)
    if limit is not None:
        raise _quota_error(limit, Platform.INSTAGRAM)

    now = datetime.now(UTC)
    values: dict[str, Any] = {
        "app_scoped_id": profile.app_scoped_id,
        "username": profile.username,
        "display_name": profile.name or profile.username,
        "profile_picture_url": profile.profile_picture_url,
        "access_token_enc": deps.cipher.encrypt(long.access_token),
        "token_expires_at": long.expires_at,
        "token_refreshed_at": now,
        "scopes": list(short.permissions) or list(oauth.scopes(deps.settings)),
        "status": AccountStatus.ACTIVE,
        "last_error": None,
        "connected_at": now,
        "disconnected_at": None,
        "connected_by_user_id": user_id,
    }
    acct = await _upsert(session, Platform.INSTAGRAM, profile.user_id, values)
    if acct is None:
        raise ApiError("account_in_use", IN_USE)
    await subscribe(session, acct, deps)
    await session.commit()
    await session.refresh(acct)
    await start_initial_sync(acct)  # FR-CON-01: recent posts and conversations
    return acct


async def _upsert(
    session: AsyncSession, platform: str, platform_account_id: str, values: dict[str, Any]
) -> SocialAccount | None:
    """Reconnect updates the existing row; otherwise insert. None when the account is live in
    another workspace (the partial unique index refuses it). A reconnect while this workspace's
    row waits to be deleted cancels the deletion and keeps its data (C-214); once the purge is
    due it is 409 (C-067: the purge would take the new connection with it)."""
    try:
        async with session.begin_nested():
            existing = await accounts.find(session, platform, platform_account_id)
            if existing is not None and existing.deletion_requested_at is not None:
                # Locked, so a Meta request making it due at once is seen, never overwritten.
                await session.refresh(existing, with_for_update=True)
                if not restorable(existing, datetime.now(UTC)):
                    raise ApiError("conflict", BEING_DELETED)
                values = {**values, **NOT_DELETING}
                log.info("account_deletion_canceled", account_id=str(existing.id))
            if existing is not None:
                await accounts.update(session, existing.id, **values)
                await session.flush()
                await session.refresh(existing)
                return existing
            acct = SocialAccount(
                platform=platform, platform_account_id=platform_account_id, **values
            )
            session.add(acct)
            await session.flush()
            return acct
    except IntegrityError as error:
        if "uq_social_accounts_live_platform_account" in str(error.orig):
            return None
        raise


async def subscribe(session: AsyncSession, acct: SocialAccount, deps: PlatformDeps) -> bool:
    """Subscribe the account to webhooks; on failure the account shows the error with Retry."""
    try:
        await adapter_for(acct, deps).subscribe_webhooks(acct)
    except PlatformError as error:
        log.warning("webhook_subscribe_failed", account_id=str(acct.id), error_code=error.code)
        status = (
            AccountStatus.NEEDS_RECONNECT
            if error.code == "account_needs_reconnect"
            else AccountStatus.ERROR
        )
        await accounts.update(session, acct.id, status=status, last_error=SUBSCRIBE_FAILED)
        return False
    await accounts.update(
        session,
        acct.id,
        webhooks_subscribed_at=datetime.now(UTC),
        **(
            {"status": AccountStatus.ACTIVE, "last_error": None}
            if acct.status == AccountStatus.ERROR
            else {}
        ),
    )
    return True


async def connect_sandbox(
    session: AsyncSession,
    deps: PlatformDeps,
    *,
    user_id: uuid.UUID,
    plan: str,
    platform: str = Platform.INSTAGRAM,
) -> SocialAccount:
    """A sandbox Instagram account, a sandbox Facebook Page (GR-29), a sandbox WhatsApp number
    with approved templates (GR-23), a sandbox YouTube channel (C-195) or sandbox Telegram chats
    (C-239), for local development (TR-PL-07)."""
    if not deps.settings.sandbox_platform_enabled:
        raise ApiError("not_found")
    whatsapp = platform == Platform.WHATSAPP
    limit = await _at_capacity(session, platform, plan)
    if limit is not None:
        raise _quota_error(limit, platform)
    suffix = secrets.token_hex(4)
    now = datetime.now(UTC)
    facebook = platform == Platform.FACEBOOK
    youtube = platform == Platform.YOUTUBE
    telegram = platform == Platform.TELEGRAM
    acct = SocialAccount(
        platform=platform,
        platform_account_id=f"{SANDBOX_PREFIX}{suffix}",
        # A sandbox is for trying the AI, so it drafts from the start (C-204: real ones start off).
        ai_mode=AiMode.SUGGEST,
        waba_id=f"{SANDBOX_PREFIX}waba_{suffix}" if whatsapp else None,
        app_scoped_id=f"{SANDBOX_PREFIX}connection_{suffix}" if telegram else None,
        username=(
            f"sandbox.wa.{suffix[:4]}"
            if whatsapp
            else f"sandbox.page.{suffix[:4]}"
            if facebook
            else f"sandbox.channel.{suffix[:4]}"
            if youtube
            else f"sandbox_tg_{suffix[:4]}"
            if telegram
            else f"sandbox.shop.{suffix[:4]}"
        ),
        display_name=(
            "Sandbox WhatsApp shop"
            if whatsapp
            else "Sandbox page"
            if facebook
            else "Sandbox channel"
            if youtube
            else "Sandbox Telegram shop"
            if telegram
            else "Sandbox shop"
        ),
        access_token_enc=deps.cipher.encrypt(f"sandbox-{secrets.token_hex(8)}"),
        token_expires_at=None if facebook or youtube or telegram else now + timedelta(days=60),
        token_refreshed_at=now,
        scopes=(
            []
            if whatsapp
            else [*facebook_oauth.SCOPES, facebook_oauth.INSIGHTS_SCOPE]
            if facebook
            else [*YOUTUBE_SCOPES]
            if youtube
            else [CAN_READ, CAN_REPLY, CAN_UNSEND]
            if telegram
            else [*oauth.BASE_SCOPES, oauth.INSIGHTS_SCOPE]
        ),
        status=AccountStatus.ACTIVE,
        connected_at=now,
        webhooks_subscribed_at=now,
        connected_by_user_id=user_id,
    )
    session.add(acct)
    await session.commit()
    await session.refresh(acct)
    if not whatsapp and not telegram:  # neither has posts or history to read
        await start_initial_sync(acct)
    return acct


# ---------------------------------------------------------------- update and disconnect


async def update_account(
    session: AsyncSession, acct: SocialAccount, patch: SocialAccountPatch, *, plan: str
) -> SocialAccount:
    values = patch.model_dump(exclude_unset=True, exclude_none=True)
    if "ai_mode" in values and values["ai_mode"] not in entitlement(plan, "ai_modes"):
        raise entitlement_error("ai_modes")
    if acct.status == AccountStatus.DISCONNECTED:
        raise ApiError("conflict", "Reconnect this account before changing its settings.")
    if values:
        await accounts.update(session, acct.id, **values)
        await session.commit()
        await session.refresh(acct)
    return acct


async def disconnect(session: AsyncSession, redis: Redis, acct: SocialAccount) -> None:
    """Delete the token at once, stop processing the account's webhooks and pause its automations
    (FR-CON-06, F-15). What was stored for it stays; Disconnect and delete data
    (services/account_deletion.request) disconnects the same way and then purges it."""
    if acct.deletion_requested_at is not None:
        return  # already disconnected, and on its way out
    now = datetime.now(UTC)
    await accounts.update(
        session,
        acct.id,
        access_token_enc=None,
        status=AccountStatus.DISCONNECTED,
        disconnected_at=now,
        last_error=None,
    )
    await pause_for_account(session, acct.id, now=now)
    await session.commit()
    await _clear_caches(redis, acct.id)
    log.info("account_disconnected", account_id=str(acct.id))


async def _clear_caches(redis: Redis, account_id: uuid.UUID) -> None:
    try:
        keys = [key async for key in redis.scan_iter(match=f"profile:{account_id}:*", count=500)]
        if keys:
            await redis.delete(*keys)
    except Exception:  # a cache is never worth failing a disconnect over
        log.warning("cache_clear_failed", account_id=str(account_id))


# ---------------------------------------------------------------- token refresh (FR-CON-05, F-05)


def refresh_due(acct: SocialAccount, now: datetime) -> bool:
    # C-195: a YouTube channel keeps a Google refresh token (no expiry) and mints access per use.
    if acct.platform == Platform.YOUTUBE:
        return False
    if acct.status != AccountStatus.ACTIVE or acct.token_expires_at is None:
        return False
    old_enough = acct.token_refreshed_at is None or now - acct.token_refreshed_at >= REFRESH_MIN_AGE
    return old_enough and acct.token_expires_at - now < REFRESH_WHEN_LEFT


async def refresh_account(session: AsyncSession, acct: SocialAccount, deps: PlatformDeps) -> bool:
    """Refresh one account's token; a failure asks the owners to reconnect (once)."""
    try:
        grant = await adapter_for(acct, deps).refresh_token(acct)
    except PlatformError as error:
        if error.retryable:
            raise
        await mark_needs_reconnect(
            session, acct, f"{platform_label(acct)} stopped accepting this connection."
        )
        await session.commit()
        return False
    await accounts.update(
        session,
        acct.id,
        access_token_enc=deps.cipher.encrypt(grant.access_token),
        token_expires_at=grant.expires_at,
        token_refreshed_at=datetime.now(UTC),
    )
    await session.commit()
    return True


async def mark_needs_reconnect(session: AsyncSession, acct: SocialAccount, reason: str) -> None:
    """F-05: status, plain-language error, and one notification per broken connection."""
    await accounts.update(session, acct.id, status=AccountStatus.NEEDS_RECONNECT, last_error=reason)
    handle = f"@{acct.username}" if acct.username else "An account"
    since = (acct.token_refreshed_at or acct.connected_at or datetime.now(UTC)).isoformat()
    await notify_admins(
        session,
        type="account_needs_reconnect",
        severity="critical",
        title=f"Reconnect {handle}",
        body=f"{handle} needs reconnecting to keep receiving messages.",
        link="/connections",
        dedupe_key=f"reconnect:{acct.id}:{since}",
    )


async def mark_disconnected_by_platform(session: AsyncSession, acct: SocialAccount) -> None:
    """The user removed our app on the platform (Meta deauthorize): drop the token, pause the
    account's automations and tell the owners."""
    if acct.status == AccountStatus.DISCONNECTED:
        return
    now = datetime.now(UTC)
    await accounts.update(
        session,
        acct.id,
        access_token_enc=None,
        status=AccountStatus.DISCONNECTED,
        disconnected_at=now,
        last_error=f"Amplychat was removed from this account in {platform_label(acct)}.",
    )
    await pause_for_account(session, acct.id, now=now)
    handle = f"@{acct.username}" if acct.username else "An account"
    await notify_admins(
        session,
        type="account_disconnected",
        severity="warning",
        title=f"{handle} was disconnected",
        body=(
            f"Amplychat was removed from {handle} in {platform_label(acct)}. "
            "Connect it again to keep receiving messages."
        ),
        link="/connections",
        dedupe_key=f"deauthorized:{acct.id}:{(acct.connected_at or datetime.now(UTC)).isoformat()}",
    )


PLATFORM_LABELS = {
    "instagram": "Instagram",
    "whatsapp": "WhatsApp",
    "facebook": "Facebook",
    "web": "Website chat",
    "youtube": "YouTube",
    "telegram": "Telegram",
}


def platform_label(acct: SocialAccount) -> str:
    return PLATFORM_LABELS.get(acct.platform, acct.platform.capitalize())
