"""YouTube data is refreshed or deleted within 30 days (C-247; YouTube API policy III.E.4).

Once a day, for each YouTube channel (``refresh_youtube_data``, jobs/tasks/youtube_comments.py):

- videos and comments YouTube was last asked about 21 days ago are read again by id, 50 at a time
  (1 unit each); one that is no longer on YouTube is deleted here, with what hangs on it;
- the channel's own name, @handle and picture are read again;
- then, whether or not YouTube could be asked (a channel to reconnect, no units left), anything
  not read for 29 days is deleted, and commenters left without a comment go too.

Figures stay as they were on their day: the policy lets a channel's own statistics be kept.
"""

from __future__ import annotations

import uuid
from collections.abc import Collection
from datetime import UTC, datetime, timedelta

from redis.asyncio import Redis
from sqlalchemy import ColumnElement, exists, func, select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from socialhood.db.tenancy import workspace_scope
from socialhood.models.automations import Comment
from socialhood.models.connections import SocialAccount
from socialhood.models.inbox import Contact
from socialhood.models.media import MediaItem
from socialhood.observability.logging import get_logger
from socialhood.platforms.buckets import YOUTUBE_POLL_CEILING, YOUTUBE_READ_UNITS, YouTubeQuota
from socialhood.platforms.deps import PlatformDeps
from socialhood.platforms.errors import PlatformError
from socialhood.platforms.youtube.adapter import YouTubeAdapter, published_media
from socialhood.platforms.youtube.comments import comments_for
from socialhood.platforms.youtube.oauth import youtube_for
from socialhood.platforms.youtube.publishing import is_sandbox_channel, videos_for
from socialhood.realtime.events import commit_and_publish
from socialhood.repositories import comment_analyses as stats
from socialhood.repositories import ingest
from socialhood.repositories import social_accounts as accounts
from socialhood.repositories.base import scoped_delete
from socialhood.services.comments import views
from socialhood.services.youtube_comments import LIVE, _flag_reconnect

log = get_logger(__name__)

REFRESH_AFTER = timedelta(days=21)
DELETE_AFTER = timedelta(days=29)
BATCH = 50  # the most ids YouTube takes in one read

video_read = func.coalesce(MediaItem.synced_at, MediaItem.created_at)
comment_read = func.coalesce(Comment.platform_read_at, Comment.created_at)


async def refresh_account(
    sessionmaker: async_sessionmaker[AsyncSession],
    redis: Redis,
    deps: PlatformDeps,
    *,
    workspace_id: uuid.UUID,
    account_id: uuid.UUID,
    now: datetime | None = None,
) -> None:
    now = now or datetime.now(UTC)
    with workspace_scope(workspace_id):
        async with sessionmaker() as session:
            acct = await accounts.get(session, account_id)
        if acct is None or acct.platform != "youtube" or is_sandbox_channel(acct):
            return
        if acct.status in LIVE:
            try:
                token = await YouTubeAdapter(deps).access_token(acct)
                await _refresh(sessionmaker, redis, deps, acct, token, now)
            except PlatformError as error:  # tomorrow again; day 29 deletes whatever happens
                log.warning(
                    "youtube_refresh_failed", account_id=str(account_id), error_code=error.code
                )
                await _flag_reconnect(sessionmaker, redis, acct, error)
        await _delete_old(sessionmaker, redis, acct, now)


async def _refresh(
    sessionmaker: async_sessionmaker[AsyncSession],
    redis: Redis,
    deps: PlatformDeps,
    acct: SocialAccount,
    token: str,
    now: datetime,
) -> None:
    quota = YouTubeQuota(redis)

    async def may_read() -> bool:
        return await quota.take(YOUTUBE_READ_UNITS, ceiling=YOUTUBE_POLL_CEILING, now=now)

    due = now - REFRESH_AFTER
    while await may_read():
        async with sessionmaker() as session:
            ids = list(
                await session.scalars(
                    select(MediaItem.platform_media_id)
                    .where(MediaItem.social_account_id == acct.id, video_read < due)
                    .limit(BATCH)
                )
            )
            if not ids:
                break
            found = {v.id: v for v in await videos_for(acct, deps).by_ids(token, ids)}
            for video in found.values():
                await ingest.upsert_media_item(
                    session, social_account_id=acct.id, media=published_media(video), synced_at=now
                )
            await session.execute(
                scoped_delete(MediaItem, social_account_id=acct.id).where(
                    MediaItem.platform_media_id.in_([i for i in ids if i not in found])
                )
            )
            await commit_and_publish(session, redis)
    while await may_read():
        async with sessionmaker() as session:
            rows = list(
                await session.scalars(
                    select(Comment)
                    .where(Comment.social_account_id == acct.id, comment_read < due)
                    .limit(BATCH)
                )
            )
            if not rows:
                break
            fresh = {
                c.platform_comment_id: c
                for c in await comments_for(acct, deps).by_ids(
                    token, [r.platform_comment_id for r in rows]
                )
            }
            gone: list[Comment] = []
            for row in rows:
                comment = fresh.get(row.platform_comment_id)
                if comment is None:
                    gone.append(row)
                    continue
                row.text = comment.text
                row.like_count = comment.like_count or 0
                row.author_username = comment.author_username
                row.platform_read_at = now
                contact = await session.get(Contact, row.contact_id) if row.contact_id else None
                if contact is not None:
                    contact.username = comment.author_username
            await _delete_comments(
                session, Comment.id.in_([r.id for r in gone]), {r.media_item_id for r in gone}
            )
            await commit_and_publish(session, redis)
    if await may_read():
        mine = await youtube_for(deps).channels(token)
        channel = next((c for c in mine if c.id == acct.platform_account_id), None)
        if channel is not None:
            async with sessionmaker() as session:
                row_ = await accounts.get(session, acct.id)
                if row_ is not None:
                    row_.username = channel.handle
                    row_.display_name = channel.title
                    row_.profile_picture_url = channel.avatar_url
                    await commit_and_publish(session, redis)


async def _delete_comments(
    session: AsyncSession, which: ColumnElement[bool], posts: Collection[uuid.UUID]
) -> None:
    """The comments, then their posts' counts."""
    if not posts:
        return
    await session.execute(scoped_delete(Comment).where(which))
    for post in await stats.recount(session, posts):
        views.queue_post(session, post)


async def _delete_old(
    sessionmaker: async_sessionmaker[AsyncSession],
    redis: Redis,
    acct: SocialAccount,
    now: datetime,
) -> None:
    limit = now - DELETE_AFTER
    async with sessionmaker() as session:
        await session.execute(
            scoped_delete(MediaItem, social_account_id=acct.id).where(video_read < limit)
        )
        old = (Comment.social_account_id == acct.id) & (comment_read < limit)
        posts = set(await session.scalars(select(Comment.media_item_id).where(old).distinct()))
        await _delete_comments(session, old, posts)
        await session.execute(
            scoped_delete(Contact, social_account_id=acct.id).where(
                Contact.created_at < limit,
                ~exists().where(Comment.contact_id == Contact.id),
            )
        )
        await commit_and_publish(session, redis)
