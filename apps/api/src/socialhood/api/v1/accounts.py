"""Connected accounts (FR-CON-01…06), the Instagram connect start (F-03) and sandbox tools
(TR-PL-07)."""

from __future__ import annotations

import secrets
import time
import uuid
from datetime import UTC, datetime, timedelta
from typing import Annotated

from fastapi import APIRouter, Query, Request, Response
from sqlalchemy.ext.asyncio import AsyncSession

from socialhood.auth.deps import (
    AnyMember,
    CanManageChannels,
    CanUseDevSandbox,
    Session,
)
from socialhood.billing.plans import current_plan
from socialhood.errors import ApiError, FieldError
from socialhood.models.connections import Platform, SocialAccount
from socialhood.models.platform import WebhookProvider
from socialhood.platforms.deps import PlatformDeps, deps_from
from socialhood.platforms.facebook.webhooks import split_payload as split_facebook
from socialhood.platforms.instagram.webhooks import split_payload
from socialhood.platforms.sandbox import whatsapp as sandbox_whatsapp
from socialhood.platforms.sandbox.adapter import is_sandbox
from socialhood.platforms.telegram.webhooks import split_update as split_telegram
from socialhood.platforms.whatsapp.webhooks import split_payload as whatsapp_split
from socialhood.realtime import events
from socialhood.repositories import messages as messages_repo
from socialhood.repositories import social_accounts as accounts
from socialhood.schemas.accounts import (
    ConnectStart,
    InstagramConnectComplete,
    SandboxAccountCreate,
    SandboxInbound,
    SandboxInboundResult,
    SocialAccountList,
    SocialAccountOut,
    SocialAccountPatch,
)
from socialhood.services import account_deletion, audit, youtube_connect
from socialhood.services import connections as service
from socialhood.services.webhook_intake import store_and_enqueue

router = APIRouter(prefix="/v1/w/{wid}", tags=["accounts"])


def _deps(request: Request) -> PlatformDeps:
    return deps_from(request.app.state.http, request.app.state.settings)


@router.get("/social-accounts", operation_id="list_social_accounts")
async def list_social_accounts(
    request: Request, ctx: AnyMember, session: Session
) -> SocialAccountList:
    deps = _deps(request)
    items = [service.account_out(a, deps) for a in await accounts.list_all(session)]
    return SocialAccountList(items=items)


@router.post("/social-accounts/instagram/connect", operation_id="start_instagram_connect")
async def start_instagram_connect(
    request: Request, ctx: CanManageChannels, session: Session
) -> ConnectStart:
    url = await service.start_instagram_connect(
        session,
        request.app.state.redis,
        _deps(request),
        workspace_id=ctx.workspace_id,
        slug=ctx.workspace.slug,
        user_id=ctx.user.id,
        plan=await current_plan(session),
    )
    return ConnectStart(authorize_url=url)


@router.post("/social-accounts/instagram/complete", operation_id="complete_instagram_connect")
async def complete_instagram_connect(
    request: Request, body: InstagramConnectComplete, ctx: CanManageChannels, session: Session
) -> SocialAccountOut:
    """Finish an Instagram connect with the nonce the OAuth callback redirected with (X-1). Only
    the member who started the connect, in the workspace they started it in, can finish it; the
    nonce works once and for 10 minutes. 404 when it expired or was used, 403 when someone else
    started it, 422 ig_not_professional, 409 account_in_use, 402 over instagram_accounts,
    502 when Instagram fails."""
    deps = _deps(request)
    acct = await service.finish_instagram_connect(
        session,
        request.app.state.redis,
        deps,
        nonce=body.nonce,
        workspace_id=ctx.workspace_id,
        user_id=ctx.user.id,
        plan=await current_plan(session),
    )
    return service.account_out(acct, deps)


@router.patch("/social-accounts/{account_id}", operation_id="update_social_account")
async def update_social_account(
    request: Request,
    account_id: uuid.UUID,
    body: SocialAccountPatch,
    ctx: CanManageChannels,
    session: Session,
) -> SocialAccountOut:
    acct = await service.get_or_404(session, account_id)
    acct = await service.update_account(session, acct, body, plan=await current_plan(session))
    await audit.record(session, ctx, "social_account.updated", "social_account", account_id)
    await session.commit()
    return service.account_out(acct, _deps(request))


@router.delete(
    "/social-accounts/{account_id}", status_code=204, operation_id="disconnect_social_account"
)
async def disconnect_social_account(
    request: Request,
    account_id: uuid.UUID,
    ctx: CanManageChannels,
    session: Session,
    delete_data: Annotated[bool, Query()] = False,
    confirm: Annotated[str | None, Query(min_length=1, max_length=200)] = None,
) -> Response:
    """Owners and admins. Three uses (FR-CON-06, C-067):

    - Disconnect (no ``delete_data``, no ``confirm``): the token is deleted at once, webhooks stop
      and automations pause; what was stored stays. A YouTube channel's data is purged 6 days
      later, as YouTube requires (C-242).
    - Disconnect and delete data (``delete_data=true&confirm=<handle or number>``): disconnects
      the same way, then 15 days later (6 for YouTube) every row, file and cached key of the
      account is purged in the background (C-214: reconnecting before ``deletion_due_at`` cancels
      it and keeps the data). Knowledge, workspace settings, billing and other accounts are kept.
    - Remove (``confirm=<handle or number>`` alone): the same purge, for a disconnected or sandbox
      account; 409 for a live one (disconnect first, or use Disconnect and delete data).

    ``confirm`` is the account's handle (with or without "@") or number, else its name; a
    mismatch is 422 on ``confirm``. Until the purge has run the account is listed with
    ``deleting`` true and its ``deletion_due_at``; it is gone from the list once done (a
    ``resync`` event follows)."""
    acct = await service.get_or_404(session, account_id)
    credential = acct.access_token_enc  # C-195: revoked with Google once it is deleted here
    if delete_data or confirm is not None:
        await account_deletion.request(
            session,
            request.app.state.redis,
            _deps(request),
            acct,
            user_id=ctx.user.id,
            confirm=confirm,
            delete_data=delete_data,
        )
    elif acct.platform == Platform.YOUTUBE:  # C-242: YouTube's rules, so its data goes too
        if acct.deletion_requested_at is None:
            await account_deletion.begin(
                session, acct, requested_by=ctx.user.id, deps=_deps(request)
            )
            await events.commit_and_publish(session, request.app.state.redis)
    else:
        await service.disconnect(session, request.app.state.redis, acct)
    await youtube_connect.revoke(acct, _deps(request), credential)
    await audit.record(
        session,
        ctx,
        "social_account.removed"
        if delete_data or confirm is not None
        else "social_account.disconnected",
        "social_account",
        account_id,
    )
    await session.commit()
    return Response(status_code=204)


@router.post("/social-accounts/{account_id}/resubscribe", operation_id="resubscribe_social_account")
async def resubscribe_social_account(
    request: Request, account_id: uuid.UUID, ctx: CanManageChannels, session: Session
) -> SocialAccountOut:
    """Retry the webhook subscription after it failed (F-03 edge case)."""
    acct = await service.get_or_404(session, account_id)
    if acct.deletion_requested_at is not None:
        raise ApiError("conflict", service.BEING_DELETED)
    await service.subscribe(session, acct, _deps(request))
    await session.commit()
    await session.refresh(acct)
    return service.account_out(acct, _deps(request))


# ---------------------------------------------------------------- sandbox (dev only)


def _require_sandbox(request: Request) -> None:
    if not request.app.state.settings.sandbox_platform_enabled:
        raise ApiError("not_found")


@router.post("/dev/sandbox/accounts", status_code=201, operation_id="create_sandbox_account")
async def create_sandbox_account(
    request: Request,
    ctx: CanUseDevSandbox,
    session: Session,
    body: SandboxAccountCreate | None = None,
) -> SocialAccountOut:
    """Connect a fake Instagram account for local development: with ``platform: facebook`` a fake
    Facebook Page (GR-29), with ``platform: whatsapp`` a fake WhatsApp number with approved
    templates (GR-23), with ``platform: youtube`` a fake YouTube channel (C-195), with
    ``platform: telegram`` fake Telegram chats (C-239)."""
    _require_sandbox(request)
    acct = await service.connect_sandbox(
        session,
        _deps(request),
        user_id=ctx.user.id,
        plan=await current_plan(session),
        platform=body.platform if body is not None else "instagram",
    )
    return service.account_out(acct, _deps(request))


@router.post("/dev/sandbox/inbound", operation_id="sandbox_inbound")
async def sandbox_inbound(
    request: Request, body: SandboxInbound, ctx: CanUseDevSandbox, session: Session
) -> SandboxInboundResult:
    """Inject a fake DM or comment. It goes through the same intake as a real webhook. For a
    sandbox YouTube channel it queues a comment poll instead, which finds the seeded comment."""
    _require_sandbox(request)
    acct = await service.get_or_404(session, body.account_id)
    if not is_sandbox(acct):
        raise ApiError("conflict", "Only sandbox accounts accept injected events.")
    if acct.platform == "youtube":
        return await _sandbox_youtube(session, acct)
    if acct.platform == "facebook":
        events = split_facebook(_sandbox_facebook_payload(acct.platform_account_id, body))
        stored = await store_and_enqueue(session, WebhookProvider.FACEBOOK, events)
        return SandboxInboundResult(stored=len(stored))
    if acct.platform == "whatsapp":
        return await _sandbox_whatsapp(session, acct, body)
    if acct.platform == "telegram":
        return await _sandbox_telegram(session, acct, body)
    if body.kind in ("status", "quality", "order"):
        raise ApiError("conflict", "Statuses, orders and quality updates are for WhatsApp numbers.")
    payload = _sandbox_payload(acct.platform_account_id, body)
    stored = await store_and_enqueue(session, WebhookProvider.INSTAGRAM, split_payload(payload))
    return SandboxInboundResult(stored=len(stored))


async def _sandbox_youtube(session: AsyncSession, acct: SocialAccount) -> SandboxInboundResult:
    """YouTube has no comment webhook (YT4): make sure the sandbox channel has a video, then queue a
    comment poll, which finds the sandbox's seeded viewer comment on it."""
    from socialhood.jobs.tasks.youtube_comments import enqueue_poll
    from socialhood.platforms.base import PlatformMedia
    from socialhood.repositories.ingest import upsert_media_item

    now = datetime.now(UTC)
    await upsert_media_item(
        session,
        social_account_id=acct.id,
        media=PlatformMedia(
            platform_media_id="sandbox_yt_demo",
            media_type="video",
            caption="Sandbox video: our starter kit",
            media_url=None,
            thumbnail_url=None,
            permalink="https://www.youtube.com/watch?v=sandbox_yt_demo",
            posted_at=now - timedelta(days=1),
        ),
        synced_at=now,
    )
    await session.commit()
    await enqueue_poll(acct.id, acct.workspace_id)
    return SandboxInboundResult(stored=0)


async def _sandbox_telegram(
    session: AsyncSession, acct: SocialAccount, body: SandboxInbound
) -> SandboxInboundResult:
    """A customer's Telegram message, as the update the bot would get. A ``from_id`` of digits is
    the customer's Telegram id."""
    if body.kind != "dm":
        raise ApiError("conflict", "Telegram chats take DMs only.")
    chosen = body.from_id or ""
    sender = int(chosen) if chosen.isdigit() else 10**9 + secrets.randbelow(10**9)
    person = {"id": sender, "is_bot": False, "first_name": body.from_username or "Sandbox customer"}
    event = split_telegram(
        {
            "update_id": secrets.randbits(48),
            "business_message": {
                "business_connection_id": acct.app_scoped_id,
                "message_id": secrets.randbits(31),
                "date": int(time.time()),
                "from": person,
                "chat": {**person, "type": "private", "username": body.from_username},
                "text": body.text or "",
            },
        }
    )
    assert event is not None
    stored = await store_and_enqueue(session, WebhookProvider.TELEGRAM, [event])
    return SandboxInboundResult(stored=len(stored))


async def _sandbox_whatsapp(
    session: AsyncSession, acct: SocialAccount, body: SandboxInbound
) -> SandboxInboundResult:
    """A sandbox WhatsApp number's inbound event, as the webhook body Meta would send."""
    if body.kind == "dm":
        sender = body.from_id or f"9198{secrets.randbelow(10**8):08d}"
        payload = sandbox_whatsapp.message(
            acct,
            sender=sender,
            name=body.from_username or "Sandbox customer",
            text=body.text or "",
        )
    elif body.kind == "status":
        wamid = await messages_repo.last_outbound_platform_id(session, acct.id, body.from_id or "")
        if wamid is None:
            raise ApiError("conflict", "Nothing has been sent to that number yet.")
        payload = sandbox_whatsapp.status(
            acct,
            wamid=wamid,
            recipient=body.from_id or "",
            state=body.delivery_status or "sent",
            error_code=body.error_code,
            error_text=body.error_text,
        )
    elif body.kind == "quality":
        payload = sandbox_whatsapp.quality(
            acct, event=body.quality_event or "UPGRADE", tier=body.tier
        )
    elif body.kind == "order":
        payload = sandbox_whatsapp.order(
            acct,
            sender=body.from_id or f"9198{secrets.randbelow(10**8):08d}",
            name=body.from_username or "Sandbox customer",
            note=body.text,
            items=[(i.retailer_id, i.quantity, i.price) for i in body.cart or []],
        )
    else:
        raise ApiError(
            "conflict", "A WhatsApp number takes DMs, orders, statuses and quality updates."
        )
    stored = await store_and_enqueue(session, WebhookProvider.WHATSAPP, whatsapp_split(payload))
    return SandboxInboundResult(stored=len(stored))


def _sandbox_referral(body: SandboxInbound) -> dict[str, object]:
    """Meta's referral object: an ad (source ADS, ad_id, ads_context_data) or an ig.me link."""
    if body.referral_source == "ad":
        referral: dict[str, object] = {
            "source": "ADS",
            "type": "OPEN_THREAD",
            "ad_id": body.ad_id or "sandbox_ad_1",
        }
        if body.ref:
            referral["ref"] = body.ref
        if body.ad_title:
            referral["ads_context_data"] = {"ad_title": body.ad_title}
        return referral
    return {"ref": body.ref or "sandbox", "source": "ig.me", "type": "OPEN_THREAD"}


def _sandbox_payload(account_ref: str, body: SandboxInbound) -> dict[str, object]:
    sender = body.from_id or f"sandbox_user_{secrets.token_hex(3)}"
    now_ms = int(time.time() * 1000)
    base: dict[str, object] = {
        "sender": {"id": sender},
        "recipient": {"id": account_ref},
        "timestamp": now_ms,
    }
    if body.kind in ("comment", "live_comment"):
        live = body.kind == "live_comment"
        value: dict[str, object] = {
            # Live comments name their id comment_id (Meta's webhook examples).
            ("comment_id" if live else "id"): f"sandbox_comment_{secrets.token_hex(8)}",
            "text": body.text,
            "from": {"id": sender, "username": body.from_username or "sandbox_customer"},
            "media": {
                "id": "sandbox_live_1" if live else "sandbox_media_1",
                "media_product_type": "LIVE" if live else "FEED",
            },
            "timestamp": (datetime.now(UTC) - timedelta(seconds=body.age_seconds or 0)).isoformat(),
        }
        entry: dict[str, object] = {
            "id": account_ref,
            "time": now_ms // 1000,
            "changes": [{"field": "live_comments" if live else "comments", "value": value}],
        }
        return {"object": "instagram", "entry": [entry]}
    item: dict[str, object] = dict(base)
    if body.kind == "dm":
        message: dict[str, object] = {
            "mid": f"sandbox_mid_{secrets.token_hex(8)}",
            "text": body.text,
        }
        if body.quick_reply_payload:
            message["quick_reply"] = {"payload": body.quick_reply_payload}
        if body.referral_source:
            message["referral"] = _sandbox_referral(body)
        item["message"] = message
    elif body.kind in ("story_reply", "story_like"):
        # reply_to.story names the story (url and id); a like is the heart sticker with no text.
        story = {
            "url": f"https://lookaside.fbsbx.com/ig_messaging_cdn/?asset_id={secrets.token_hex(6)}",
            "id": body.story_id or f"{account_ref}_story_0",
        }
        message = {"mid": f"sandbox_mid_{secrets.token_hex(8)}", "reply_to": {"story": story}}
        if body.kind == "story_like":
            message["attachments"] = [{"type": "like_heart"}]
        else:
            message["text"] = body.text
        item["message"] = message
    elif body.kind == "story_mention":
        item["message"] = {
            "mid": f"sandbox_mid_{secrets.token_hex(8)}",
            "attachments": [
                {
                    "type": "story_mention",
                    "payload": {
                        "url": "https://lookaside.fbsbx.com/ig_messaging_cdn/"
                        f"?asset_id={secrets.token_hex(6)}"
                    },
                }
            ],
        }
    elif body.kind == "postback":
        item["postback"] = {
            "mid": f"sandbox_mid_{secrets.token_hex(8)}",
            "title": body.text,
            "payload": body.postback_payload or "SANDBOX_POSTBACK",
        }
    elif body.kind == "referral":
        item["referral"] = _sandbox_referral(body)
    else:  # optin
        item["optin"] = {"type": "notification_messages", "notification_messages_status": "resume"}
    entry = {"id": account_ref, "time": now_ms // 1000, "messaging": [item]}
    return {"object": "instagram", "entry": [entry]}


FACEBOOK_REFUSED = {
    "live_comment": "Live comments on Facebook aren't supported yet.",
    "story_reply": "Facebook Pages have no story replies.",
    "story_like": "Facebook Pages have no story likes.",
    "story_mention": "Facebook Pages have no story mentions.",
}


def _sandbox_facebook_referral(body: SandboxInbound) -> dict[str, object]:
    """Messenger's referral object: a click-to-Messenger ad, or an m.me link with ?ref=."""
    if body.referral_source == "ad":
        referral: dict[str, object] = {
            "source": "ADS",
            "type": "OPEN_THREAD",
            "ad_id": body.ad_id or "sandbox_ad_1",
        }
        if body.ref:
            referral["ref"] = body.ref
        if body.ad_title:
            referral["ads_context_data"] = {"ad_title": body.ad_title}
        return referral
    return {"ref": body.ref or "sandbox", "source": "SHORTLINK", "type": "OPEN_THREAD"}


def _sandbox_facebook_payload(page_ref: str, body: SandboxInbound) -> dict[str, object]:
    """A Page webhook body (GR-29): Messenger events under ``messaging``, a comment as a ``feed``
    change. Shapes follow Meta's docs and are unverified until a real Page confirms them."""
    if body.kind in FACEBOOK_REFUSED:
        raise ApiError("validation_error", errors=[FieldError("kind", FACEBOOK_REFUSED[body.kind])])
    sender = body.from_id or f"sandbox_user_{secrets.token_hex(3)}"
    now_ms = int(time.time() * 1000)
    if body.kind == "comment":
        post_id = f"{page_ref}_post_0"  # a post the sandbox lists for the Page
        created = datetime.now(UTC) - timedelta(seconds=body.age_seconds or 0)
        value: dict[str, object] = {
            "from": {"id": sender, "name": body.from_username or "Sandbox customer"},
            "post_id": post_id,
            "comment_id": f"{post_id}_{secrets.token_hex(6)}",
            "parent_id": post_id,
            "created_time": int(created.timestamp()),
            "message": body.text,
            "item": "comment",
            "verb": "add",
        }
        entry: dict[str, object] = {
            "id": page_ref,
            "time": now_ms // 1000,
            "changes": [{"field": "feed", "value": value}],
        }
        return {"object": "page", "entry": [entry]}
    item: dict[str, object] = {
        "sender": {"id": sender},
        "recipient": {"id": page_ref},
        "timestamp": now_ms,
    }
    if body.kind == "dm":
        message: dict[str, object] = {
            "mid": f"sandbox_mid_{secrets.token_hex(8)}",
            "text": body.text,
        }
        if body.quick_reply_payload:
            message["quick_reply"] = {"payload": body.quick_reply_payload}
        if body.referral_source:
            message["referral"] = _sandbox_facebook_referral(body)
        item["message"] = message
    elif body.kind == "postback":
        item["postback"] = {
            "mid": f"sandbox_mid_{secrets.token_hex(8)}",
            "title": body.text,
            "payload": body.postback_payload or "SANDBOX_POSTBACK",
        }
    elif body.kind == "referral":
        item["referral"] = _sandbox_facebook_referral(body)
    else:  # optin
        item["optin"] = {"type": "notification_messages", "notification_messages_status": "resume"}
    entry = {"id": page_ref, "time": now_ms // 1000, "messaging": [item]}
    return {"object": "page", "entry": [entry]}
