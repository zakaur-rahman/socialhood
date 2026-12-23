"""Everything a platform gives about one post, for its Insights tab (C-234).

- Views over time and the rates come from the snapshots, against the median of the account's
  previous posts of the format at the same age (fewer than MIN_COMPARABLE_POSTS: no median).
- Figures by day, retention and breakdowns are read from the platform when the tab opens
  (``PlatformAdapter.get_media_details``) and kept for an hour; they change slowly. When it can't
  be read, ``status`` says why and those parts are empty.
"""

from __future__ import annotations

import asyncio
import statistics
import uuid
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import asdict

from pydantic import TypeAdapter
from redis.asyncio import Redis
from sqlalchemy.ext.asyncio import AsyncSession

from socialhood.models.analytics import WINDOW_AGES
from socialhood.models.connections import SocialAccount
from socialhood.models.media import MediaItem, MediaType
from socialhood.observability.logging import get_logger
from socialhood.platforms.capabilities import Capability
from socialhood.platforms.deps import PlatformDeps
from socialhood.platforms.details import Breakdown, BreakdownName, MediaDetails
from socialhood.platforms.errors import PlatformError
from socialhood.platforms.registry import adapter_for
from socialhood.repositories import social_accounts as accounts
from socialhood.schemas.analytics import (
    MIN_COMPARABLE_POSTS,
    BreakdownRow,
    InsightBreakdown,
    InsightDay,
    InsightTotals,
    PostInsights,
    RateComparison,
    RateName,
    ViewsPoint,
)
from socialhood.services.analytics import live, queries, snapshots
from socialhood.services.analytics.ages import STORY_LIFETIME, age_name, windows_for
from socialhood.services.analytics.common import View, load_post

log = get_logger(__name__)

CACHE_S = 3600
RETRY_S = 60  # an answer with a part missing for now
TOP_ROWS = 10
_details = TypeAdapter(MediaDetails)

# Shown as counts: a top list (not the whole), or numbers small enough to say plainly.
COUNTS: frozenset[BreakdownName] = frozenset(
    {
        "search_terms",
        "external_sites",
        "cities",
        "reactions",
        "clicks",
        "shared_to",
        "profile_actions",
    }
)
PER_VIEW: dict[RateName, str] = {
    "like_rate": "likes",
    "comment_rate": "comments",
    "share_rate": "shares",
    "save_rate": "saves",
}
GIVEN: tuple[RateName, ...] = ("skip_rate", "avg_view_percent")


def median(values: Iterable[float | None]) -> float | None:
    known = [v for v in values if v is not None]
    return round(statistics.median(known), 2) if len(known) >= MIN_COMPARABLE_POSTS else None


def rate(name: RateName, figures: Mapping[str, int]) -> float | None:
    """A rate in % from figures at one age; None unless both of its numbers are known."""
    if name in GIVEN:
        given = figures.get(name)
        return None if given is None else float(given)
    views, count = figures.get("views"), figures.get(PER_VIEW[name])
    return round(count / views * 100, 2) if views and count is not None else None


def rates(own: Mapping[str, int], earlier: Sequence[Mapping[str, int]]) -> list[RateComparison]:
    return [
        RateComparison(rate=name, value=value, typical=median(rate(name, e) for e in earlier))
        for name in (*PER_VIEW, *GIVEN)
        if (value := rate(name, own)) is not None
    ]


def views_over_time(
    post: MediaItem,
    own: queries.Snapshots,
    earlier: Sequence[queries.Snapshots],
    now_views: int | None,
    view: View,
) -> list[ViewsPoint]:
    """The post's readings and now, in order, with the typical post at each age: also at the ages
    still ahead of it."""

    def views_at(snaps: queries.Snapshots, window: str) -> int | None:
        return snaps[window].metrics.get("views") if window in snaps else None

    points = []
    for window in windows_for(post.media_type):
        views = views_at(own, window)
        typical = median(views_at(snaps, window) for snaps in earlier)
        if views is not None or typical is not None:
            hours = WINDOW_AGES[window].total_seconds() / 3600
            points.append(
                ViewsPoint(age=age_name(window), hours=hours, views=views, typical=typical)
            )
    if now_views is not None:
        age = max(0.0, (view.now - post.posted_at).total_seconds() / 3600)
        points.append(ViewsPoint(age="now", hours=round(age, 2), views=now_views))
    return sorted(points, key=lambda p: p.hours)


def breakdown(found: Breakdown) -> InsightBreakdown:
    rows = [(key, value) for key, value in found.values.items() if value > 0]
    whole = sum(value for _, value in rows)
    counts = found.name in COUNTS
    rows.sort(key=(lambda r: r[0]) if found.name == "ages" else (lambda r: -r[1]))
    return InsightBreakdown(
        name=found.name,
        of=found.of,
        unit="count" if counts else "percent",
        rows=[
            BreakdownRow(key=key, value=value if counts else round(value / whole * 100, 1))
            for key, value in rows[:TOP_ROWS]
        ],
    )


async def _read(
    redis: Redis, deps: PlatformDeps, view: View, post: MediaItem, acct: SocialAccount | None
) -> MediaDetails:
    """The platform's details, from the last hour's reading when there is one."""
    if acct is None or acct.status not in snapshots.LIVE_STATUSES:
        return MediaDetails(missing="unavailable")
    if post.media_type == MediaType.STORY and post.posted_at + STORY_LIFETIME <= view.now:
        return MediaDetails()  # gone; its own readings are still shown
    if Capability.POST_INSIGHTS not in view.capabilities(acct):
        return MediaDetails(missing="permission")
    key = f"postdetails:{post.id}"
    if cached := await redis.get(key):
        return _details.validate_json(cached)
    try:
        found = await adapter_for(acct, deps).get_media_details(
            acct,
            post.platform_media_id,
            media_type=post.media_type,
            posted_at=post.posted_at,
            permalink=post.permalink,
        )
    except PlatformError as error:
        log.info("post_details_unavailable", post_id=str(post.id), error_code=error.code)
        found = MediaDetails(missing="unavailable", partial=True)
    # Access may be granted, or two days pass, within the hour: those answers cost no call.
    if found.missing in (None, "unavailable"):
        ttl = RETRY_S if found.partial else CACHE_S
        await redis.set(key, _details.dump_json(found), ex=ttl)
    return found


async def post_insights(
    session: AsyncSession, redis: Redis, deps: PlatformDeps, view: View, post_id: uuid.UUID
) -> PostInsights:
    post = await load_post(session, post_id)
    acct = await accounts.get(session, post.social_account_id)
    earlier, _, _ = await queries.earlier_posts(session, view, post, queries.BaselineQuery())
    snaps = await queries.snapshots_for(session, [post.id, *(e.id for e in earlier)])
    own = snaps.get(post.id, {})
    measured = [e for e in earlier if snaps.get(e.id)]
    at_age = await queries.post_performance(session, view, post.id)
    figures = queries.figures_at(post, own, at_age.age)
    same_age = [queries.figures_at(e, snaps[e.id], at_age.age) for e in measured]

    details, performance = await asyncio.gather(
        _read(redis, deps, view, post, acct),
        live.live_performance(session, redis, deps, view, post.id),
    )
    return PostInsights(
        performance=performance,
        views_over_time=views_over_time(
            post, own, [snaps[e.id] for e in measured], performance.metrics.views, view
        ),
        typical_posts=len(measured),
        rates_age=at_age.age,
        rates=rates(figures.values if figures else {}, [f.values for f in same_age if f]),
        status=details.missing or "ok",
        totals=InsightTotals(**details.totals),
        days=[InsightDay(**asdict(day)) for day in details.days],
        retention=list(details.retention),
        retention_rank=details.retention_rank,
        breakdowns=[breakdown(b) for b in details.breakdowns],
    )
