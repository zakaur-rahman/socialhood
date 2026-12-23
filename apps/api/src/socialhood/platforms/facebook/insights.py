"""Facebook Page post insights for the metric snapshots (C-131; FR-ANL-01). The adapter's
``get_media_insights`` delegates here.

A Page post's figures, read with the Page token and the ``read_insights`` permission (asked for
only when FB_REQUEST_INSIGHTS_SCOPE is on; the adapter drops Capability.POST_INSIGHTS without it):

- ``GET /{post_id}/insights?metric=post_media_view,post_total_media_view_unique,post_clicks`` with
  ``period=lifetime``: views, reach and clicks. Meta replaced the older impressions metrics
  (``post_impressions`` and friends) with these "media view" ones, so the old names are not asked
  for.
- ``GET /{post_id}?fields=shares``: how many times the post was shared (Meta puts shares on the
  post, not in insights).

Likes (reactions) and comments come from the live counts, as for every other post. A value
Facebook does not give is a known unknown (None), never an error that stops the snapshot job: the
shared helpers of the Instagram insights module treat a refusal that way and still raise
retryable failures and a dead token.

Unverified until a real Page returns them (docs/verification.md, C-131): the three metric names and
that they take ``period=lifetime``; that ``values[0].value`` is a plain number for each; that a
Page post (an id with ``_``) and a video id both answer; ``shares.count``; how soon after posting
the figures exist.
"""

from __future__ import annotations

import re
from collections import Counter
from collections.abc import Callable, Mapping
from typing import Any

from socialhood.platforms.base import MediaInsights
from socialhood.platforms.details import Breakdown, MediaDetails, known, read_all
from socialhood.platforms.errors import PlatformError
from socialhood.platforms.http import PlatformHttp
from socialhood.platforms.instagram.insights import (
    GENDERS,
    _breakdown,
    _get,
    _int,
    _metrics,
    _raw,
    _scaled,
    _value,
)
from socialhood.platforms.instagram.reads import GRAPH_ID

# Facebook's post metric -> the MediaInsights field (PostMetric key) it fills.
POST_METRIC_KEYS: dict[str, str] = {
    "post_media_view": "views",
    "post_total_media_view_unique": "reach",
    "post_clicks": "clicks",
}

# A post's Insights (C-234): breakdowns of the views, then what comes as an object by type.
VIEW_SPLITS = {"is_from_followers": "followers", "is_from_ads": "ads"}
TYPE_METRICS = ("post_reactions_by_type_total", "post_clicks_by_type")
VIDEO_METRICS = (
    "post_video_avg_time_watched",
    "post_video_view_time",
    "post_video_retention_graph",
    "post_video_views_organic",
    "post_video_views_paid",
    "post_video_view_time_by_age_bucket_and_gender",
    "post_video_view_time_by_country_id",
    "post_video_view_time_by_region_id",
    "post_video_views_by_distribution_type",
)
# A Reel answers on its video (``/{video_id}/video_insights``), not on the Page post.
REEL_METRICS = (
    "post_video_avg_time_watched",
    "post_video_view_time",
    "post_video_retention_graph",
    "blue_reels_play_count",
    "fb_reels_replay_count",
    "post_video_followers",
    "post_video_likes_by_reaction_type",
)
REEL_LINK = re.compile(r"/reel/(\d+)")


def _post_id(media_ref: str) -> str:
    if not GRAPH_ID.match(media_ref):
        raise PlatformError("platform_rejected", message="Not a Facebook post id")
    return media_ref


async def media_insights(
    http: PlatformHttp, graph: Callable[[str], str], token: str, media_ref: str
) -> MediaInsights:
    """The post's lifetime figures now: views, reach, clicks and shares."""
    post = _post_id(media_ref)
    items = await _metrics(
        http,
        graph(f"{post}/insights"),
        POST_METRIC_KEYS,
        endpoint="post.insights",
        token=token,
        params={"period": "lifetime"},
    )
    values: dict[str, int | None] = {
        key: _value(items.get(name)) for name, key in POST_METRIC_KEYS.items()
    }
    body = await _get(
        http, graph(post), endpoint="post.shares", token=token, params={"fields": "shares"}
    )
    values["shares"] = _shares(body)
    return MediaInsights(**values)


def _shares(body: Any) -> int | None:
    """``shares.count``; a post nobody shared has no ``shares`` field, which is zero."""
    if not isinstance(body, dict):
        return None
    shares = body.get("shares")
    if isinstance(shares, dict):
        return _int(shares.get("count"))
    return 0 if "shares" not in body else None


def _by_type(item: Mapping[str, Any] | None) -> dict[str, float]:
    """An insight whose value is an object: ``{"like": 12, "love": 3}``."""
    raw = _raw(item)
    if not isinstance(raw, Mapping):
        return {}
    return {
        str(key): float(value)
        for key, value in raw.items()
        if isinstance(value, int | float) and not isinstance(value, bool)
    }


def _view_split(item: Mapping[str, Any] | None, dimension: str) -> dict[str, float]:
    """Views by a yes/no dimension, as ``yes`` and ``no``. The docs don't show the answer's shape,
    so each one the Graph API uses for a breakdown is read."""
    found: dict[str, float] = {k: float(v) for k, v in _breakdown(item).items()} or _by_type(item)
    values = item.get("values") if isinstance(item, Mapping) else None
    for row in values if not found and isinstance(values, list) else []:
        if isinstance(row, Mapping) and dimension in row and _int(row.get("value")) is not None:
            found[str(row[dimension])] = float(row["value"])
    out: Counter[str] = Counter()
    for key, value in found.items():
        out["yes" if key.lower() in ("1", "true", dimension) else "no"] += value  # type: ignore[assignment]
    return dict(out)


def _retention(item: Mapping[str, Any] | None) -> list[float]:
    """% still watching at 40 equal steps, in order. Given as fractions of 1 or as percent."""
    steps = {int(k): v for k, v in _by_type(item).items() if k.isdigit()}
    scale = 100 if max(steps.values(), default=0) <= 2 else 1
    return [round(steps[step] * scale, 1) for step in sorted(steps)]


def _ages_and_genders(item: Mapping[str, Any] | None) -> tuple[dict[str, float], dict[str, float]]:
    """``{"F.25-34": ms}`` as watch time by age and by gender."""
    ages: dict[str, float] = {}
    genders: dict[str, float] = {}
    for key, value in _by_type(item).items():
        gender, _, age = key.partition(".")
        if age:
            ages[age] = ages.get(age, 0) + value
        name = GENDERS.get(gender, "other")
        genders[name] = genders.get(name, 0) + value
    return dict(sorted(ages.items())), genders


async def media_details(
    http: PlatformHttp,
    graph: Callable[[str], str],
    token: str,
    media_ref: str,
    *,
    media_type: str,
    permalink: str | None,
) -> MediaDetails:
    """What Facebook gives beyond the totals. A metric it refuses is left out."""
    post = _post_id(media_ref)
    reel = REEL_LINK.search(permalink or "")
    lifetime = {"period": "lifetime"}

    def read(path: str, metrics: tuple[str, ...], name: str, **params: Any) -> Any:
        return _metrics(
            http,
            graph(path),
            metrics,
            endpoint=f"post.insights.{name}",
            token=token,
            params={**lifetime, **params},
        )

    async def none() -> dict[str, Any]:
        return {}

    if reel:
        video = read(f"{reel.group(1)}/video_insights", REEL_METRICS, "reel")
    elif media_type in ("video", "reel"):
        video = read(f"{post}/insights", VIDEO_METRICS, "video")
    else:
        video = none()
    answers, partial = await read_all(
        read(f"{post}/insights", TYPE_METRICS, "types"),
        video,
        *(
            read(f"{post}/insights", ("post_media_view",), dimension, breakdown=dimension)
            for dimension in VIEW_SPLITS
        ),
    )
    types, watch, *splits = (answer or {} for answer in answers)
    followers, ads = (
        _view_split(found.get("post_media_view"), dimension)
        for found, dimension in zip(splits, VIEW_SPLITS, strict=True)
    )
    ages, genders = _ages_and_genders(watch.get("post_video_view_time_by_age_bucket_and_gender"))
    totals = {
        "avg_view_seconds": _scaled(watch.get("post_video_avg_time_watched"), 1000),
        "watch_minutes": _scaled(watch.get("post_video_view_time"), 60_000),
        "first_plays": _value(watch.get("blue_reels_play_count")),
        "replays": _value(watch.get("fb_reels_replay_count")),
        "follows": _value(watch.get("post_video_followers")),
        "organic_views": _value(watch.get("post_video_views_organic")),
        "paid_views": _value(watch.get("post_video_views_paid")),
    }
    reactions = _by_type(types.get("post_reactions_by_type_total")) or _by_type(
        watch.get("post_video_likes_by_reaction_type")
    )
    return MediaDetails(
        totals={key: value for key, value in totals.items() if value is not None},
        retention=_retention(watch.get("post_video_retention_graph")),
        breakdowns=known(
            Breakdown("followers", _named(followers, "followers", "others")),
            Breakdown("ads", _named(ads, "ads", "organic") if ads.get("yes") else {}),
            Breakdown("reactions", {_reaction(k): v for k, v in reactions.items()}),
            Breakdown("clicks", _by_type(types.get("post_clicks_by_type"))),
            Breakdown("ages", ages),
            Breakdown("genders", genders),
            Breakdown("countries", _by_type(watch.get("post_video_view_time_by_country_id"))),
            Breakdown("regions", _by_type(watch.get("post_video_view_time_by_region_id"))),
            Breakdown("distribution", _by_type(watch.get("post_video_views_by_distribution_type"))),
        ),
        partial=partial,
    )


def _named(split: Mapping[str, float], yes: str, no: str) -> dict[str, float]:
    return {name: split[key] for key, name in (("yes", yes), ("no", no)) if key in split}


def _reaction(key: str) -> str:
    """``REACTION_LOVE`` and ``love`` are the same reaction."""
    return key.lower().removeprefix("reaction_")
