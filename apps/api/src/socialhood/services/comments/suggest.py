"""AI suggest in the comment reply box (C-241): a reply for the member to edit and send.

The model reads the post's own text (a caption or a YouTube description, never the picture or
video), the comment's thread and the knowledge base, as data (TR-AI-04), through the drafting that
inbox suggestions use: 2 credits, refunded when it fails, and no link, email address or phone
number the business didn't write. Nothing is stored or sent. With AI analysis off for the account
no comment reaches the provider (FR-PRV-02), so there is no suggestion.
"""

from __future__ import annotations

import uuid
from typing import Literal

from sqlalchemy import or_, select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from socialhood.ai.metering import QuotaExceeded
from socialhood.ai.provider import AIError
from socialhood.errors import ApiError
from socialhood.models.automations import Comment
from socialhood.models.media import MediaItem
from socialhood.observability.logging import get_logger
from socialhood.repositories import social_accounts
from socialhood.schemas.posts import CommentSuggestion
from socialhood.services.comments.actions import DELETED
from socialhood.services.suggestions import drafting

log = get_logger(__name__)

THREAD_COMMENTS = 12
POST_CHARS = 2000
OTHER = "(someone else) "
PRIVATE = (
    "this is a private message to the commenter, not a public comment. It may greet them and say "
    "it is about their comment. You are already in their DMs: never ask them to send a DM."
)
NO_CREDITS = "Your AI credits are used up until they reset."
AI_OFF = "AI is off for this account. Turn on AI analysis in Connections to get suggestions."
AI_UNAVAILABLE = "The AI couldn't write a reply just now. Try again."


async def suggest_reply(
    session: AsyncSession,
    sessionmaker: async_sessionmaker[AsyncSession],
    comment_id: uuid.UUID,
    kind: Literal["reply", "dm"],
) -> CommentSuggestion:
    comment = await session.scalar(select(Comment).where(Comment.id == comment_id))
    if comment is None:
        raise ApiError("not_found")
    if comment.deleted_at is not None:
        raise ApiError("conflict", DELETED)
    acct = await social_accounts.get(session, comment.social_account_id)
    if acct is None:
        raise ApiError("not_found")
    if not acct.ai_analysis_enabled:
        raise ApiError("conflict", AI_OFF)
    caption = await session.scalar(
        select(MediaItem.caption).where(MediaItem.id == comment.media_item_id)
    )
    post = (caption or "").strip()[:POST_CHARS] or "(no text)"
    lines = await _thread(session, comment)
    brand = await drafting.load_brand(session)
    request = drafting.DraftRequest(
        workspace_id=comment.workspace_id,
        feature="reply_suggestion",
        platform=acct.platform,
        lines=lines,
        query=comment.text[: drafting.QUERY_CHARS],
        ref_type="comment",
        ref_id=comment.id,
        instructions=PRIVATE if kind == "dm" else None,
        # Only what the business wrote: a commenter's link is never repeated.
        quotable=[post, *(line.text for line in lines if line.speaker == "business")],
        task="comment_reply",
        post=post,
    )
    await session.commit()  # no transaction stays open while the model runs
    try:
        draft = await drafting.draft(sessionmaker, request, brand=brand)
    except QuotaExceeded as error:
        raise ApiError("quota_exceeded", NO_CREDITS) from error
    except AIError as error:
        log.warning("comment_suggest_failed", comment_id=str(comment_id), error_code=error.code)
        raise ApiError("service_unavailable", AI_UNAVAILABLE) from error
    return CommentSuggestion(text=draft.reply, missing_info=draft.missing_info)


async def _thread(session: AsyncSession, target: Comment) -> list[drafting.Line]:
    """The thread's latest comments with our replies, oldest first. Threads are flat: every reply
    names the top-level comment, which is always kept, as is the target."""
    root = target.parent_platform_comment_id or target.platform_comment_id
    found = await session.scalars(
        select(Comment)
        .where(
            Comment.social_account_id == target.social_account_id,
            Comment.media_item_id == target.media_item_id,
            Comment.deleted_at.is_(None),
            or_(
                Comment.platform_comment_id == root,
                Comment.parent_platform_comment_id == root,
            ),
        )
        .order_by(
            (Comment.id == target.id).desc(),
            (Comment.platform_comment_id == root).desc(),
            Comment.commented_at.desc(),
        )
        .limit(THREAD_COMMENTS)
    )
    lines: list[drafting.Line] = []
    for row in sorted(found, key=lambda c: (c.commented_at, c.id)):
        who = "" if row.author_platform_user_id == target.author_platform_user_id else OTHER
        lines.append(drafting.Line("customer", f"{who}{row.text}", row.id == target.id))
        if row.our_reply_text:
            lines.append(drafting.Line("business", row.our_reply_text))
    return lines
