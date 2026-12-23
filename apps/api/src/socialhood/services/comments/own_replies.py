"""Replies the account made in the platform's own app (C-233): Instagram, Facebook and YouTube.

The comment intake meets the account's own comments (a webhook, the backfill or the YouTube poll)
and doesn't store them. One that replies to a stored comment is kept as that comment's public
reply, as if it had been sent from Amplychat, so the comment shows it and stops needing a reply.
"""

from __future__ import annotations

from sqlalchemy import or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from socialhood.models.automations import Comment
from socialhood.models.connections import SocialAccount
from socialhood.platforms.events import InboundComment
from socialhood.repositories import comment_analyses as stats
from socialhood.services.comments import views


def _addresses(text: str, name: str | None) -> bool:
    """Whether a reply opens with the person's name ("@ben thanks"), as the apps write it."""
    name = (name or "").lstrip("@").casefold()
    said = text.strip().lstrip("@").casefold()
    if not name or not said.startswith(name):
        return False
    after = said[len(name) : len(name) + 1]
    return not (after.isalnum() or after in {"_", "."})


async def record(session: AsyncSession, acct: SocialAccount, event: InboundComment) -> int:
    """Mark what the account's reply ``event`` answers; returns how many comments.

    A thread is flat (every reply carries the top-level comment as its parent), so the person
    answered is the one the reply names, else the author of the parent comment: their unanswered
    comments in the thread up to the reply are answered. A reply already recorded, Amplychat's own
    included, changes nothing."""
    if not event.parent_id:
        return 0
    thread = list(
        (
            await session.scalars(
                select(Comment)
                .where(
                    Comment.social_account_id == acct.id,
                    or_(
                        Comment.platform_comment_id == event.parent_id,
                        Comment.parent_platform_comment_id == event.parent_id,
                    ),
                )
                .order_by(Comment.id)
                .with_for_update(),
                execution_options={"populate_existing": True},
            )
        ).all()
    )
    if any(c.our_reply_platform_id == event.platform_comment_id for c in thread):
        return 0
    asked = [c for c in thread if c.commented_at <= event.occurred_at]
    named = {c.author_platform_user_id for c in asked if _addresses(event.text, c.author_username)}
    people = named or {
        c.author_platform_user_id for c in asked if c.platform_comment_id == event.parent_id
    }
    answered = [
        c for c in asked if c.our_replied_at is None and c.author_platform_user_id in people
    ]
    if not answered:
        return 0
    for comment in answered:
        comment.our_reply_platform_id = event.platform_comment_id
        comment.our_reply_text = event.text
        comment.our_replied_at = event.occurred_at
    await session.flush()
    await views.queue_comments(session, [c.id for c in answered])
    for item in await stats.recount(session, {c.media_item_id for c in answered}):
        views.queue_post(session, item)
    return len(answered)
