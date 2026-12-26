"""What the tool modules share (TR-AGT-03, FR-AGT-05, FR-AGT-06, TA.4): registration with the
role bound, time arguments resolved by agent/timeparse.py, capped lists, short labels for
citations (AnswerRef), accounts by handle, and the caveats every area uses.

Errors: a tool raises ``ApiError`` like the services it calls, so the step stores a code and a
plain message the model can explain. Another workspace's ids are ``not_found``, exactly like ids
that don't exist (the session is in the run's workspace scope), so nothing reveals a row exists.
A time phrase the resolver can't read is ``validation_error`` naming the argument, and the model
asks the member (FR-AGT-06).
"""

from __future__ import annotations

import functools
import uuid
from collections.abc import Callable, Sequence
from datetime import date, datetime, timedelta
from typing import Any, Literal

from pydantic import BaseModel, Field

from socialhood.agent import visuals
from socialhood.agent.registry import (
    Release,
    ToolContext,
    ToolHandler,
    ToolResult,
    ToolSpec,
    registry,
)
from socialhood.agent.timeparse import (
    MONTH_ABBR,
    ResolvedInstant,
    ResolvedRange,
    TimeParseError,
    calendar_days,
    instant_label,
    resolve_instant,
    resolve_range,
    span_label,
)
from socialhood.auth.deps import ROLE_RANK
from socialhood.errors import ApiError, FieldError
from socialhood.models.agent import RiskTier
from socialhood.models.connections import AccountStatus, SocialAccount
from socialhood.models.identity import Role
from socialhood.models.inbox import Contact
from socialhood.models.media import MediaItem
from socialhood.repositories import social_accounts
from socialhood.schemas.agent import AnswerRef, AnswerRefKind, Visual
from socialhood.services import reports
from socialhood.services.analytics.ages import format_of
from socialhood.services.analytics.common import View, capabilities_from

LIST_DEFAULT = 10
LIST_MAX = 25
LABEL_CHARS = 60
TEXT_CHARS = 280  # a message, comment or caption in a result
ADMIN_ONLY = "Only owners and admins can use this, as in the app."
FACEBOOK_NOT_CONNECTED = (
    "Facebook isn't connected: connect a Facebook Page in Connections to include it, so for now "
    "only Instagram (and WhatsApp for messages) is covered."
)

PlatformName = Literal["instagram", "whatsapp", "facebook", "telegram"]


def limit_field(default: int = LIST_DEFAULT, maximum: int = LIST_MAX) -> Any:
    """The ``limit`` argument of a list tool."""
    return Field(
        default=default, ge=1, le=maximum, description=f"How many to list (at most {maximum})."
    )


# ---------------------------------------------------------------- registration


def tool[I: BaseModel, R: ToolResult](
    *,
    name: str,
    label: str,
    description: str,
    input_model: type[I],
    result_model: type[R],
    tier: RiskTier = RiskTier.READ,
    min_role: Role = Role.AGENT,
) -> Callable[[ToolHandler[I, R]], ToolSpec[I, R]]:
    """Register an R1 tool (read or draft). The handler also refuses a principal below
    ``min_role`` itself (``forbidden``), so the bound holds whoever calls it (§8)."""

    def register(handler: ToolHandler[I, R]) -> ToolSpec[I, R]:
        @functools.wraps(handler)
        async def bounded(ctx: ToolContext, args: I) -> R:
            if ROLE_RANK[ctx.principal.role] < ROLE_RANK[min_role]:
                raise ApiError("forbidden", ADMIN_ONLY)
            return await handler(ctx, args)

        return registry.register(
            ToolSpec(
                name=name,
                label=label,
                description=description,
                input_model=input_model,
                result_model=result_model,
                tier=tier,
                release=Release.R1,
                min_role=min_role,
                handler=bounded,
            )
        )

    return register


# ---------------------------------------------------------------- time (FR-AGT-05)


class Period(BaseModel):
    """A resolved range as the answer states it (UTC ends, label in the workspace's zone), with
    the phrase it came from: the member's, or the tool's default ("the last 90 days")."""

    phrase: str | None = None
    start: datetime
    end: datetime
    label: str
    rule: str | None = None  # the rule applied to an ambiguous phrase

    @classmethod
    def of(cls, resolved: ResolvedRange) -> Period:
        return cls(
            phrase=resolved.phrase,
            start=resolved.start,
            end=resolved.end,
            label=resolved.label,
            rule=resolved.rule,
        )


class Days(BaseModel):
    """Calendar days in the workspace's zone, both included (analytics), with the phrase they
    came from."""

    phrase: str | None = None
    since: date
    until: date
    label: str
    rule: str | None = None


def _bad_time(argument: str, error: TimeParseError) -> ApiError:
    return ApiError("validation_error", str(error), errors=[FieldError(argument, str(error))])


def period(
    ctx: ToolContext,
    phrase: str | None,
    *,
    default: str | None,
    upcoming: bool = False,
    argument: str = "range",
) -> ResolvedRange | None:
    """``phrase`` (or ``default`` when there is none) resolved in the workspace's zone."""
    text = (phrase or "").strip() or default
    if text is None:
        return None
    try:
        return resolve_range(text, now=ctx.now, tz=ctx.timezone, upcoming=upcoming)
    except TimeParseError as error:
        raise _bad_time(argument, error) from error


def days(ctx: ToolContext, resolved: ResolvedRange) -> Days:
    """The analytics days for a resolved range (timeparse.calendar_days)."""
    since, until = calendar_days(resolved, ctx.timezone)
    return Days(
        phrase=resolved.phrase,
        since=since,
        until=until,
        label=span_label(since, until),
        rule=resolved.rule,
    )


def instant(ctx: ToolContext, phrase: str, *, argument: str = "when") -> ResolvedInstant:
    try:
        return resolve_instant(phrase, now=ctx.now, tz=ctx.timezone)
    except TimeParseError as error:
        raise _bad_time(argument, error) from error


def when(ctx: ToolContext, at: datetime | None) -> str | None:
    """A stored time as the answer states it, in the workspace's zone."""
    return instant_label(at, ctx.timezone, ctx.now) if at is not None else None


# ---------------------------------------------------------------- lists and text


def capped[T](items: Sequence[T], limit: int) -> tuple[list[T], int]:
    """The first ``limit`` items and how many more there are."""
    return list(items[:limit]), max(len(items) - limit, 0)


def clip(text: str | None, chars: int = TEXT_CHARS) -> str | None:
    """Text for a result, on one line and at most ``chars`` characters."""
    if text is None:
        return None
    compact = " ".join(text.split())
    return compact if len(compact) <= chars else compact[: chars - 1].rstrip() + "…"


def more_words(shown: int, more: int, noun: str) -> str:
    """ "3 posts", or "10 posts (12 more)"."""
    plural = noun if shown == 1 else f"{noun}s"
    return f"{shown} {plural}" + (f" ({more} more)" if more else "")


# ---------------------------------------------------------------- citations (FR-AGT-01)


def ref(
    kind: AnswerRefKind, record_id: uuid.UUID, label: str, parent_id: uuid.UUID | None = None
) -> AnswerRef:
    """``parent_id`` is where the record is shown: a comment's post, a scheduled message's
    conversation."""
    return AnswerRef(
        kind=kind, id=record_id, label=clip(label, LABEL_CHARS) or kind, parent_id=parent_id
    )


# VIS-13: ids of report refs come from the week and the account, so the same report is one source.
REPORT_NAMESPACE = uuid.UUID("5d6c1b0e-7a3f-4c52-9a84-3f1e2b7c9d10")


def report_week(ctx: ToolContext, since: date, until: date) -> date | None:
    """The Monday of the latest finished week (Monday to Sunday, in the workspace's zone) that
    lies wholly inside ``since``..``until``, or None when none does or it is older than the
    report can show. Whether a figure matches a report is a matter of dates, never of the model."""
    zone_name = ctx.timezone.key
    latest = reports.latest_week(zone_name, ctx.now)
    monday = reports.monday_of(until)
    if monday + timedelta(days=6) > until:
        monday -= timedelta(weeks=1)
    monday = min(monday, latest)
    oldest = latest - timedelta(weeks=reports.MAX_WEEKS_BACK)
    return monday if monday >= since and monday >= oldest else None


def report_ref(
    ctx: ToolContext, since: date, until: date, account: SocialAccount | None
) -> list[AnswerRef]:
    """The weekly report for the latest finished week inside the period (one account when the
    question was about one), as the refs of a result; empty when no whole week fits."""
    monday = report_week(ctx, since, until)
    if monday is None:
        return []
    sunday = monday + timedelta(days=6)
    who = f"{handle(account)}, " if account is not None else ""
    label = f"Weekly report, {who}{span_label(monday, sunday)}"
    key = f"{monday.isoformat()}:{account.id if account is not None else ''}"
    return [
        AnswerRef(
            kind="report",
            id=uuid.uuid5(REPORT_NAMESPACE, key),
            label=clip(label, LABEL_CHARS) or "Weekly report",
            parent_id=account.id if account is not None else None,
            week=monday,
        )
    ]


def visual[V: Visual](ctx: ToolContext, kind: str, build: Callable[[], V]) -> V | None:
    """The tool's visual (GR-38), or None with AGENT_VISUALS_ENABLED off or when it can't be
    built (the result and the answer stand). The tool's own role check has already run."""
    if not ctx.platform.settings.agent_visuals_enabled:
        return None
    return visuals.safe(kind, build)


def quoted(text: str | None) -> str:
    """ "“Too expensive for me”" for a comment or message label."""
    return f"“{clip(text, LABEL_CHARS - 2) or ''}”"


def contact_name(contact: Contact | None) -> str:
    if contact is None:
        return "a customer"
    if contact.display_name:
        return contact.display_name
    return f"@{contact.username}" if contact.username else "a customer"


FORMAT_WORDS = {"feed": "Post", "reel": "Reel", "story": "Story"}


def post_label_of(media_type: str, posted_at: datetime, ctx: ToolContext) -> str:
    """ "Reel of 26 Sep", "Post of 3 Jan 2025" (the year when it isn't this one)."""
    local = posted_at.astimezone(ctx.timezone)
    year = "" if local.year == ctx.now.astimezone(ctx.timezone).year else f" {local.year}"
    kind = FORMAT_WORDS[format_of(media_type)]
    return f"{kind} of {local.day} {MONTH_ABBR[local.month - 1]}{year}"


def post_label(item: MediaItem, ctx: ToolContext) -> str:
    return post_label_of(item.media_type, item.posted_at, ctx)


def post_ref(item: MediaItem, ctx: ToolContext) -> AnswerRef:
    return ref("post", item.id, post_label(item, ctx))


# ---------------------------------------------------------------- accounts


def handle(acct: SocialAccount) -> str:
    if acct.username:
        return f"@{acct.username}"
    return acct.display_name or acct.phone_number or acct.platform.capitalize()


PLATFORM_NAMES = {"instagram": "Instagram", "facebook": "Facebook", "youtube": "YouTube"}
_PLATFORM_WORDS = {
    "instagram": "instagram",
    "insta": "instagram",
    "ig": "instagram",
    "facebook": "facebook",
    "fb": "facebook",
    "facebook page": "facebook",
    "youtube": "youtube",
    "yt": "youtube",
}


def platform_of(value: str | None) -> str | None:
    """The platform a member named ("insta", "FB", "YouTube"), or None."""
    return _PLATFORM_WORDS.get((value or "").strip().casefold())


async def find_account(
    ctx: ToolContext, account: str | None, platform: str | None = None
) -> SocialAccount | None:
    """A connected account of the workspace by id, @handle, name or platform ("instagram" when
    there is one Instagram account); None when ``account`` is empty. Anything else is
    ``not_found``. With ``platform``, only that platform's accounts are looked at: several
    accounts on different platforms often share a name (owner's report, 2026-12-22). A text that
    starts with “@” is a handle first, a name second."""
    text = (account or "").strip()
    if not text:
        return None
    accounts = await social_accounts.list_all(ctx.session)
    on = platform_of(platform)
    try:
        wanted = uuid.UUID(text)
    except ValueError:
        wanted = None
    if wanted is not None:
        matches = [a for a in accounts if a.id == wanted]
    else:
        name = text.lstrip("@").casefold()
        pool = [a for a in accounts if a.platform == on] if on else accounts
        by_handle = [a for a in pool if (a.username or "").casefold() == name]
        by_name = [a for a in pool if (a.display_name or "").casefold() == name]
        matches = (
            (by_handle if text.startswith("@") else [])
            or list({a.id: a for a in by_handle + by_name}.values())
            or [a for a in pool if a.platform == platform_of(name)]
        )
    if len(matches) == 1:
        return matches[0]
    where = f"{PLATFORM_NAMES[on]} account" if on else "account"
    if matches:
        names = ", ".join(f"{handle(a)} ({platform_name(a)})" for a in matches)
        raise ApiError("conflict", f"Several {where}s match “{text}”: {names}. Which one?")
    raise ApiError("not_found", f"No connected {where} matches “{text}”.")


def platform_name(acct: SocialAccount) -> str:
    return PLATFORM_NAMES.get(acct.platform, acct.platform.capitalize())


async def account_scope(
    ctx: ToolContext, acct: SocialAccount | None, platform: str | None
) -> list[uuid.UUID] | None:
    """The accounts a question is about: the one account; else every account on the platform the
    member named (none connected: an empty list, so nothing is found); else None, for all."""
    if acct is not None:
        return [acct.id]
    on = platform_of(platform)
    if on is None:
        return None
    return [a.id for a in await social_accounts.list_all(ctx.session) if a.platform == on]


def facebook_asked(*values: str | None) -> bool:
    """Whether the member asked about Facebook (FR-AGT-06)."""
    return any((v or "").strip().lower() in ("facebook", "fb", "facebook page") for v in values)


async def facebook_unconnected(ctx: ToolContext, *values: str | None) -> bool:
    """The member asked about Facebook and the workspace has no Facebook Page connected
    (FR-AGT-06; Pages connect since GR-29)."""
    if not facebook_asked(*values):
        return False
    accounts = await social_accounts.list_all(ctx.session)
    return not any(
        a.platform == "facebook" and a.status != AccountStatus.DISCONNECTED for a in accounts
    )


def analytics_view(ctx: ToolContext) -> View:
    """The analytics services' view: the workspace's zone, the run's clock and what each account
    can do (insights granted or not)."""
    return View(
        timezone=ctx.timezone.key, now=ctx.now, capabilities=capabilities_from(ctx.platform)
    )
