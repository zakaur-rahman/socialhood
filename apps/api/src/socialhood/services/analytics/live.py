"""A post's figures right now (C-233): read from the platform when a member opens the post.

Any platform with posts. The answer is a lifetime ``PostPerformance`` read at ``captured_at``,
kept for CACHE_S so reopening a post doesn't call the platform again; it is not a snapshot, so
comparisons at an age never use it. When the platform can't be read (an account to reconnect, a
Story that is down, a rate limit, YouTube's daily units used up, an error), the latest stored
figures are returned with the time they were read.
"""

from __future__ import annotations

import asyncio
import uuid

from redis.asyncio import Redis
from sqlalchemy.ext.asyncio import AsyncSession

from socialhood.models.analytics import WINDOW_AGES, SnapshotWindow
from socialhood.models.media import MediaItem, MediaType
from socialhood.observability.logging import get_logger
from socialhood.platforms.buckets import (
    YOUTUBE_POLL_CEILING,
    YOUTUBE_READ_UNITS,
    TokenBuckets,
    YouTubeQuota,
)
from socialhood.platforms.capabilities import Capability
from socialhood.platforms.deps import PlatformDeps
from socialhood.platforms.errors import PlatformError
from socialhood.platforms.registry import adapter_for
from socialhood.realtime.events import commit_and_publish
from socialhood.repositories import social_accounts as accounts
from socialhood.schemas.analytics import PostPerformance
from socialhood.services.analytics import queries, snapshots
from socialhood.services.analytics.ages import FINAL_FROM, STORY_LIFETIME
from socialhood.services.analytics.common import View, load_post
from socialhood.services.comments import views

log = get_logger(__name__)

CACHE_S = 60
READS = 2  # the counts, then the insights


async def _read(
    session: AsyncSession, redis: Redis, deps: PlatformDeps, view: View, post: MediaItem
) -> queries.Figures | None:
    """The post's figures from the platform, or None when it can't be read now."""
    acct = await accounts.get(session, post.social_account_id)
    if acct is None or acct.status not in snapshots.LIVE_STATUSES:
        return None
    if post.media_type == MediaType.STORY and post.posted_at + STORY_LIFETIME <= view.now:
        return None
    try:
        adapter = adapter_for(acct, deps)
        if not snapshots.measured(adapter, acct):
            return None
        if acct.platform == "youtube" and not await YouTubeQuota(redis).take(
            READS * YOUTUBE_READ_UNITS, ceiling=YOUTUBE_POLL_CEILING, now=view.now
        ):
            return None
        counts, insights = await snapshots.read_metrics(
            adapter,
            acct,
            post,
            SnapshotWindow.CONNECT,  # a reading at no age: the counts and the insights
            Capability.POST_INSIGHTS in adapter.capabilities_for(acct),
            TokenBuckets(redis),
            asyncio.sleep,
        )
    except PlatformError as error:
        log.info("live_figures_unavailable", post_id=str(post.id), error_code=error.code)
        return None
    metrics = snapshots.snapshot_metrics(counts, insights)
    if not metrics:
        return None
    if counts is not None:  # the post's own counts, on the page's header and the grid
        fresh = (
            post.like_count if counts.like_count is None else counts.like_count,
            post.comments_count if counts.comments_count is None else counts.comments_count,
        )
        if fresh != (post.like_count, post.comments_count):
            post.like_count, post.comments_count = fresh
            await session.flush()
            views.queue_post(session, post)
    final = post.posted_at + WINDOW_AGES[FINAL_FROM] <= view.now
    return queries.Figures("lifetime", metrics, view.now, final)


async def live_performance(
    session: AsyncSession, redis: Redis, deps: PlatformDeps, view: View, post_id: uuid.UUID
) -> PostPerformance:
    post = await load_post(session, post_id)
    key = f"postlive:{post.id}"
    if cached := await redis.get(key):
        return PostPerformance.model_validate_json(cached)
    stored = await queries.post_performance(session, view, post.id, "lifetime")
    figures = await _read(session, redis, deps, view, post)
    if figures is None:
        return stored
    out = stored.model_copy(
        update={
            "captured_at": figures.captured_at,
            "insights_final": figures.insights_final,
            "metrics": figures.metrics(),
            "extra_metrics": figures.extra(),
        }
    )
    await commit_and_publish(session, redis)
    await redis.set(key, out.model_dump_json(), ex=CACHE_S)
    return out
