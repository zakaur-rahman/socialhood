"""What a platform says about one post beyond its totals (C-234): figures by day, how long people
watched, and breakdowns (where views came from, who watched, which reactions).

Read when a member opens a post's Insights, never by the snapshot jobs. Every platform gives a
different set, and a read it refuses is a known unknown: the part is left out, never estimated.
"""

from __future__ import annotations

import asyncio
from collections.abc import Awaitable, Mapping, Sequence
from dataclasses import dataclass, field
from datetime import date
from typing import Any, Literal

from socialhood.observability.logging import get_logger
from socialhood.platforms.errors import PlatformError

log = get_logger("socialhood.platforms")

# Whose figures a breakdown holds: the post's own viewers, or (Instagram gives no viewers per
# post) the whole account's followers, or the people it reached or who engaged this month.
Audience = Literal["post", "followers", "reached", "engaged"]
BreakdownName = Literal[
    "sources",
    "search_terms",
    "external_sites",
    "playback",
    "devices",
    "systems",
    "followers",
    "ads",
    "distribution",
    "ages",
    "genders",
    "countries",
    "regions",
    "cities",
    "reactions",
    "clicks",
    "shared_to",
    "profile_actions",
]


@dataclass(frozen=True)
class Breakdown:
    """One figure split by a dimension: ``{dimension value: number}``."""

    name: BreakdownName
    values: Mapping[str, float]
    of: Audience = "post"


@dataclass(frozen=True, kw_only=True)
class DayFigures:
    day: date
    views: int | None = None
    likes: int | None = None
    comments: int | None = None
    shares: int | None = None
    follows: int | None = None
    watch_minutes: int | None = None


@dataclass(frozen=True, kw_only=True)
class MediaDetails:
    # Totals that are not snapshot metrics: the fields of schemas.analytics.InsightTotals.
    totals: Mapping[str, int] = field(default_factory=dict)
    days: Sequence[DayFigures] = ()
    # % of plays still watching at equal steps from the start to the end; replays can pass 100.
    retention: Sequence[float] = ()
    # YouTube: how it holds viewers against videos of a similar length (50 is the middle).
    retention_rank: float | None = None
    breakdowns: Sequence[Breakdown] = ()
    # Why there is nothing: access not granted, too young, or it can't be read now.
    missing: Literal["permission", "too_early", "unavailable"] | None = None
    partial: bool = False  # a part failed for now: worth reading again soon


async def read_all(*reads: Awaitable[Any]) -> tuple[list[Any], bool]:
    """The reads' answers, run together, and whether any failed for now. A refused read is None. A
    dead token raises, and so does a platform that answered none of them."""
    answers = await asyncio.gather(*reads, return_exceptions=True)
    failures = [a for a in answers if isinstance(a, BaseException)]
    for failure in failures:
        if not isinstance(failure, PlatformError) or failure.code == "account_needs_reconnect":
            raise failure
        log.info("post_details_unavailable", platform_code=failure.platform_code)
    retryable = [f for f in failures if isinstance(f, PlatformError) and f.retryable]
    if answers and len(retryable) == len(answers):
        raise retryable[0]
    return [None if isinstance(a, BaseException) else a for a in answers], bool(retryable)


def known(*breakdowns: Breakdown) -> tuple[Breakdown, ...]:
    """The breakdowns that hold anything above zero."""
    return tuple(b for b in breakdowns if any(v > 0 for v in b.values.values()))
