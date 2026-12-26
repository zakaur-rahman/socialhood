"""Changing a message we sent, where the platform allows it (Telegram, C-240): edit its text, or
unsend it for both sides. Like a reaction (services/reactions), the platform is called in the
request, so the member sees the answer at once, and the row changes only after it agreed.
"""

from __future__ import annotations

import uuid
from datetime import datetime

from redis.asyncio import Redis
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from socialhood.billing.entitlements import check_account_writable
from socialhood.errors import ApiError, FieldError
from socialhood.models.inbox import Contact, Conversation, Direction, Message, MessageSource
from socialhood.platforms.base import SentMessages
from socialhood.platforms.capabilities import Capability, require
from socialhood.platforms.deps import PlatformDeps
from socialhood.platforms.errors import PlatformError
from socialhood.platforms.registry import adapter_for
from socialhood.realtime import events
from socialhood.repositories import social_accounts as accounts
from socialhood.services import sending
from socialhood.services.conversations import human_agent_for
from socialhood.services.ingest import edit_row, unsend_row
from socialhood.services.reply_window import may_send, reply_window

NOT_OURS = "Only messages sent from Amplychat can be changed."
TEXT_ONLY = "Only a plain text message can be edited. You can unsend this one instead."


async def change(
    session: AsyncSession,
    redis: Redis,
    conv: Conversation,
    message_id: uuid.UUID,
    text: str | None,
    *,
    deps: PlatformDeps,
    now: datetime,
) -> tuple[Message, bool]:
    """Set the message's text, or unsend it with None; returns it and whether it changed. Queues
    message.updated and conversation.updated; the caller records the audit event and commits."""
    msg = await session.scalar(
        select(Message)
        .where(Message.id == message_id, Message.conversation_id == conv.id)
        .with_for_update()
    )
    if msg is None:
        raise ApiError("not_found")
    if msg.deleted_at is not None:
        if text is None:
            return msg, False  # unsent already
        raise ApiError("validation_error", "This message was unsent.")
    ref = msg.platform_message_id
    if msg.direction != Direction.OUTBOUND or msg.source == MessageSource.NATIVE_APP or not ref:
        raise ApiError("validation_error", NOT_OURS)
    acct = await accounts.get(session, conv.social_account_id)
    contact = await session.get(Contact, conv.contact_id)
    if acct is None or contact is None:
        raise ApiError("not_found")
    sending.check_account(acct)
    await check_account_writable(session, acct)
    caps = sending.capabilities(acct, deps)
    require(caps, Capability.UNSEND if text is None else Capability.EDIT_SENT)
    if text is not None:
        if msg.text == text:
            return msg, False
        # Telegram drops a message's buttons when only its text is sent again.
        if msg.kind != "text" or msg.attachments or msg.buttons or msg.quick_replies:
            raise ApiError("validation_error", TEXT_ONLY)
        if problem := sending.text_limit_error(conv.platform, text):
            raise ApiError("validation_error", errors=[FieldError("text", problem)])
        window = reply_window(conv.platform, conv.last_inbound_at, human_agent=False, now=now)
        if not may_send(window, "human"):
            raise ApiError("reply_window_closed", sending.window_closed_detail(conv.platform))

    adapter = adapter_for(acct, deps)
    if not isinstance(adapter, SentMessages):
        raise ApiError("capability_unavailable")
    try:
        if text is None:
            await adapter.unsend_message(acct, ref)
        else:
            await adapter.edit_message(acct, contact.platform_user_id, ref, text)
    except PlatformError as error:
        from socialhood.services.comments.actions import _refused

        raise await _refused(session, redis, acct, error) from error

    # shortcut: an unsent message's file stays in storage until the workspace is deleted, because a
    # saved reply or an automation may use the same one; look for other uses if that matters.
    latest = (
        await unsend_row(session, msg, now)
        if text is None
        else await edit_row(session, msg, text, now)
    )
    await session.flush()
    name = await sending.sender_name(session, msg.sent_by_user_id)
    events.queue_message(session, msg, created=False, sent_by_name=name)
    if latest is not None:
        human_agent = await human_agent_for(
            session, latest, enabled=deps.settings.ig_human_agent_enabled
        )
        await events.queue_conversation(
            session, latest, now=now, contact=contact, human_agent=human_agent
        )
    return msg, True
