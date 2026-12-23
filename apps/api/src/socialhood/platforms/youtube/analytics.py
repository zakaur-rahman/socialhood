"""YouTube Analytics reports (Phase 4): watch time and subscriber change.

``GET youtubeanalytics.googleapis.com/v2/reports`` has its own quota, apart from the Data API's.
Its data lags about two days, so a young video or a recent day answers an empty ``rows`` (read as
"nothing yet", not as zeros: every figure is None). The sandbox channel answers fixed numbers.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime, timedelta
from typing import Any, Protocol
from zoneinfo import ZoneInfo

from socialhood.platforms.deps import PlatformDeps
from socialhood.platforms.details import (
    Breakdown,
    BreakdownName,
    DayFigures,
    MediaDetails,
    known,
    read_all,
)
from socialhood.platforms.youtube.client import google_http

REPORTS_URL = "https://youtubeanalytics.googleapis.com/v2/reports"
VIDEO_METRICS = (
    "views,estimatedMinutesWatched,averageViewDuration,averageViewPercentage,subscribersGained"
)
DAY_METRICS = "views,estimatedMinutesWatched,subscribersGained,subscribersLost"
# A post's Insights (C-234). Analytics metric -> the InsightTotals field it fills.
TOTAL_KEYS = {
    "engagedViews": "engaged_views",
    "estimatedMinutesWatched": "watch_minutes",
    "averageViewDuration": "avg_view_seconds",
    "subscribersGained": "follows",
    "subscribersLost": "unfollows",
    "videosAddedToPlaylists": "playlist_adds",
    "dislikes": "dislikes",
}
VIDEO_DAY_METRICS = "views,likes,comments,shares,subscribersGained,estimatedMinutesWatched"
DAYS_SHOWN = timedelta(days=90)  # figures by day: the last 90 days of an older video
# Breakdown -> (dimension, metric).
SPLITS: dict[BreakdownName, tuple[str, str]] = {
    "sources": ("insightTrafficSourceType", "views"),
    "playback": ("insightPlaybackLocationType", "views"),
    "devices": ("deviceType", "views"),
    "systems": ("operatingSystem", "views"),
    "followers": ("subscribedStatus", "views"),
    "countries": ("country", "views"),
    "ages": ("ageGroup", "viewerPercentage"),
    "genders": ("gender", "viewerPercentage"),
    "shared_to": ("sharingService", "shares"),
}
# Breakdowns YouTube gives only as a top list: (dimension, extra filter).
TOPS: dict[BreakdownName, tuple[str, str]] = {
    "search_terms": ("insightTrafficSourceDetail", ";insightTrafficSourceType==YT_SEARCH"),
    "external_sites": ("insightTrafficSourceDetail", ";insightTrafficSourceType==EXT_URL"),
    "cities": ("city", ""),
}
TOP_ROWS = "10"
KEYS = {"user_specified": "other", "SUBSCRIBED": "followers", "UNSUBSCRIBED": "others"}


def pacific_day(at: datetime) -> date:
    """YouTube Analytics counts days in Pacific time, wherever the channel is."""
    return at.astimezone(ZoneInfo("America/Los_Angeles")).date()


def report_rows(body: Any) -> list[dict[str, Any]]:
    """Every row by column name."""
    if not isinstance(body, dict):
        return []
    names = [str(h.get("name")) for h in body.get("columnHeaders") or [] if isinstance(h, dict)]
    return [
        dict(zip(names, row, strict=False))
        for row in body.get("rows") or []
        if isinstance(row, list)
    ]


def _amount(raw: Any) -> float:
    return float(raw) if isinstance(raw, int | float) and not isinstance(raw, bool) else 0.0


def split_key(raw: Any) -> str:
    """``age18-24`` as ``18-24``, ``age65-`` as ``65+``; other values as YouTube names them."""
    key = str(raw)
    if key.startswith("age"):
        key = key.removeprefix("age")
        return f"{key[:-1]}+" if key.endswith("-") else key
    return KEYS.get(key, key)


def split(body: Any, name: BreakdownName, dimension: str, metric: str) -> Breakdown:
    return Breakdown(
        name,
        {
            split_key(r[dimension]): _amount(r.get(metric))
            for r in report_rows(body)
            if dimension in r
        },
    )


@dataclass(frozen=True, kw_only=True)
class VideoReport:
    views: int | None = None
    watch_minutes: int | None = None
    avg_view_seconds: int | None = None
    avg_view_percent: int | None = None
    subscribers_gained: int | None = None


@dataclass(frozen=True, kw_only=True)
class DayReport:
    views: int | None = None
    watch_minutes: int | None = None
    subscribers_gained: int | None = None
    subscribers_lost: int | None = None


def _number(raw: Any) -> int | None:
    if isinstance(raw, bool) or not isinstance(raw, int | float):
        return None
    return round(raw)


def row_values(body: Any) -> dict[str, int | None]:
    """The first row by column name; no rows (or a malformed body) is an empty mapping."""
    if not isinstance(body, dict):
        return {}
    rows = body.get("rows") or []
    if not rows or not isinstance(rows[0], list):
        return {}
    names = [h.get("name") for h in body.get("columnHeaders") or [] if isinstance(h, dict)]
    return {str(n): _number(v) for n, v in zip(names, rows[0], strict=False)}


def video_report(body: Any) -> VideoReport:
    v = row_values(body)
    return VideoReport(
        views=v.get("views"),
        watch_minutes=v.get("estimatedMinutesWatched"),
        avg_view_seconds=v.get("averageViewDuration"),
        avg_view_percent=v.get("averageViewPercentage"),
        subscribers_gained=v.get("subscribersGained"),
    )


def day_report(body: Any) -> DayReport:
    v = row_values(body)
    return DayReport(
        views=v.get("views"),
        watch_minutes=v.get("estimatedMinutesWatched"),
        subscribers_gained=v.get("subscribersGained"),
        subscribers_lost=v.get("subscribersLost"),
    )


class YouTubeAnalytics(Protocol):
    async def video(
        self, token: str, video_id: str, *, since: date, until: date
    ) -> VideoReport: ...

    async def day(self, token: str, day: date) -> DayReport: ...

    async def details(
        self, token: str, video_id: str, *, since: date, until: date
    ) -> MediaDetails: ...


class HttpYouTubeAnalytics:
    def __init__(self, deps: PlatformDeps) -> None:
        self.http = google_http(deps.http)

    async def _report(self, endpoint: str, token: str, params: dict[str, str]) -> Any:
        return await self.http.request(
            "GET",
            REPORTS_URL,
            endpoint=endpoint,
            token=token,
            params={"ids": "channel==MINE", **params},
        )

    async def video(self, token: str, video_id: str, *, since: date, until: date) -> VideoReport:
        body = await self._report(
            "analytics.video",
            token,
            {
                "metrics": VIDEO_METRICS,
                "filters": f"video=={video_id}",
                "startDate": since.isoformat(),
                "endDate": until.isoformat(),
            },
        )
        return video_report(body)

    async def day(self, token: str, day: date) -> DayReport:
        body = await self._report(
            "analytics.day",
            token,
            {"metrics": DAY_METRICS, "startDate": day.isoformat(), "endDate": day.isoformat()},
        )
        return day_report(body)

    async def details(self, token: str, video_id: str, *, since: date, until: date) -> MediaDetails:
        """Every report YouTube gives on one video, read together. One it refuses is left out."""

        def report(metrics: str, dimension: str = "", extra: str = "", **more: str) -> Any:
            params = {
                "metrics": metrics,
                "filters": f"video=={video_id}{extra}",
                "startDate": since.isoformat(),
                "endDate": until.isoformat(),
                **more,
            }
            if dimension:
                params["dimensions"] = dimension
            return self._report(f"analytics.video.{dimension or 'totals'}", token, params)

        answers, partial = await read_all(
            report(",".join(TOTAL_KEYS)),
            report(
                VIDEO_DAY_METRICS,
                "day",
                sort="day",
                startDate=max(since, until - DAYS_SHOWN).isoformat(),
            ),
            report("audienceWatchRatio,relativeRetentionPerformance", "elapsedVideoTimeRatio"),
            *(report(metric, dimension) for dimension, metric in SPLITS.values()),
            *(
                report("views", dimension, extra, sort="-views", maxResults=TOP_ROWS)
                for dimension, extra in TOPS.values()
            ),
        )
        totals, days, retention, *rest = answers
        splits, tops = rest[: len(SPLITS)], rest[len(SPLITS) :]
        points = sorted(
            report_rows(retention), key=lambda r: _amount(r.get("elapsedVideoTimeRatio"))
        )
        ranks = [
            _amount(p["relativeRetentionPerformance"])
            for p in points
            if p.get("relativeRetentionPerformance") is not None
        ]
        return MediaDetails(
            totals={
                key: value
                for name, key in TOTAL_KEYS.items()
                if (value := row_values(totals).get(name)) is not None
            },
            days=[
                DayFigures(
                    day=date.fromisoformat(row["day"]),
                    views=_number(row.get("views")),
                    likes=_number(row.get("likes")),
                    comments=_number(row.get("comments")),
                    shares=_number(row.get("shares")),
                    follows=_number(row.get("subscribersGained")),
                    watch_minutes=_number(row.get("estimatedMinutesWatched")),
                )
                for row in report_rows(days)
                if "day" in row
            ],
            retention=[round(_amount(p.get("audienceWatchRatio")) * 100, 1) for p in points],
            retention_rank=round(sum(ranks) / len(ranks) * 100, 1) if ranks else None,
            breakdowns=known(
                *(
                    split(body, name, dimension, metric)
                    for body, (name, (dimension, metric)) in zip(
                        splits, SPLITS.items(), strict=True
                    )
                ),
                *(
                    split(body, name, dimension, "views")
                    for body, (name, (dimension, _)) in zip(tops, TOPS.items(), strict=True)
                ),
            ),
            partial=partial,
        )


class SandboxYouTubeAnalytics:
    """The sandbox channel's fixed numbers."""

    async def video(self, token: str, video_id: str, *, since: date, until: date) -> VideoReport:
        return VideoReport(
            views=120,
            watch_minutes=45,
            avg_view_seconds=30,
            avg_view_percent=55,
            subscribers_gained=3,
        )

    async def day(self, token: str, day: date) -> DayReport:
        return DayReport(views=200, watch_minutes=80, subscribers_gained=5, subscribers_lost=1)

    async def details(self, token: str, video_id: str, *, since: date, until: date) -> MediaDetails:
        count = min((until - since).days, 30)
        daily = [round(640 * 0.8**i) + 12 for i in range(count)]
        return MediaDetails(
            totals={
                "engaged_views": 2240,
                "watch_minutes": 45,
                "avg_view_seconds": 30,
                "follows": 3,
                "unfollows": 1,
                "playlist_adds": 6,
                "dislikes": 2,
            },
            days=[
                DayFigures(
                    day=since + timedelta(days=i),
                    views=views,
                    likes=views // 18,
                    comments=views // 90,
                    shares=views // 60,
                    follows=views // 300,
                    watch_minutes=views // 3,
                )
                for i, views in enumerate(daily)
            ],
            retention=[round(100 - 62 * (i / 99) ** 0.6, 1) for i in range(100)],
            retention_rank=64.0,
            breakdowns=known(
                Breakdown(
                    "sources",
                    {
                        "SHORTS": 2050,
                        "YT_SEARCH": 310,
                        "YT_CHANNEL": 180,
                        "SUBSCRIBER": 150,
                        "EXT_URL": 90,
                        "RELATED_VIDEO": 40,
                    },
                ),
                Breakdown("search_terms", {"linen dress": 120, "how to style linen": 64}),
                Breakdown("external_sites", {"WhatsApp": 52, "instagram.com": 21}),
                Breakdown("playback", {"SHORTS_FEED": 2050, "WATCH": 640, "CHANNEL": 130}),
                Breakdown("devices", {"MOBILE": 2480, "DESKTOP": 210, "TV": 90, "TABLET": 40}),
                Breakdown("systems", {"ANDROID": 1720, "IOS": 760, "WINDOWS": 180}),
                Breakdown("followers", {"followers": 540, "others": 2280}),
                Breakdown("countries", {"IN": 2010, "AE": 320, "US": 210, "GB": 140}),
                Breakdown("cities", {"Mumbai": 420, "Delhi": 380, "Dubai": 190}),
                Breakdown("ages", {"18-24": 38, "25-34": 41, "35-44": 14, "45-54": 7}),
                Breakdown("genders", {"female": 61, "male": 38, "other": 1}),
                Breakdown("shared_to", {"WHATS_APP": 24, "COPY_PASTE": 11, "INSTAGRAM": 6}),
            ),
        )


def analytics_for(acct_is_sandbox: bool, deps: PlatformDeps) -> YouTubeAnalytics:
    """The sandbox's, a test's fake (it serves both), else Google's."""
    if acct_is_sandbox:
        return SandboxYouTubeAnalytics()
    from socialhood.platforms.youtube.oauth import youtube_for

    client = youtube_for(deps)
    if hasattr(client, "video_reports"):
        return client  # type: ignore[return-value]
    return HttpYouTubeAnalytics(deps)
