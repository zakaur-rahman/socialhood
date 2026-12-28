"""Post detail and a post's comments (T6.3; FR-CMT-03, FR-CMT-04, UX-SCR-05).

The comment list is newest first (commented_at, then id), paged with the inbox's cursor format, and
narrowed by one filter chip (schemas/posts.py ``CommentFilter``): the sentiment chips and the
intent chips count analysed comments that are not spam, spam counts analysed spam, hidden counts
comments hidden on the platform, needs_reply is the nav badge's rule (``needs_reply_conditions``)
and important is ``important_conditions``: unanswered comments that ask something, want to buy,
are negative or have 10+ likes. Deleted comments are never listed.
"""

from __future__ import annotations

import uuid
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime, timedelta

from sqlalchemy import ColumnElement, and_, func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from socialhood.errors import ApiError
from socialhood.models.analytics import CommentAnalysis
from socialhood.models.automations import AnalysisStatus, Comment
from socialhood.models.media import MediaItem, MediaType
from socialhood.repositories import comments as comments_repo
from socialhood.repositories.automations import escape_like
from socialhood.repositories.comments import CommentRow
from socialhood.schemas.posts import (
    COMMENT_FILTER_INTENTS,
    CommentCounts,
    CommentFilter,
    CommentList,
    PostDetail,
)
from socialhood.services.comments import trivial, views
from socialhood.services.conversations import decode_cursor, encode_cursor


async def post_or_404(session: AsyncSession, post_id: uuid.UUID) -> MediaItem:
    item = await comments_repo.get_media_item(session, post_id)
    if item is None:
        raise ApiError("not_found")
    return item


async def get_post(session: AsyncSession, post_id: uuid.UUID, *, now: datetime) -> PostDetail:
    item = await post_or_404(session, post_id)
    detail = views.post_detail(item)
    detail.needs_reply_count = (await needs_reply_counts(session, [item.id], now=now)).get(
        item.id, 0
    )
    return detail


def filter_condition(name: CommentFilter, *, now: datetime) -> ColumnElement[bool] | None:
    """The chip as a condition on Comment and its (outer-joined) CommentAnalysis."""
    analysed = Comment.analysis_status == AnalysisStatus.DONE
    if name == "all":
        return None
    if name == "hidden":
        return Comment.hidden.is_(True)
    if name == "needs_reply":
        return and_(*needs_reply_conditions(now))
    if name == "important":
        return and_(*important_conditions())
    if name == "spam":
        return analysed & CommentAnalysis.is_spam.is_(True)
    not_spam = analysed & CommentAnalysis.is_spam.is_(False)
    if name in ("positive", "neutral", "negative"):
        return not_spam & (CommentAnalysis.sentiment == name)
    return not_spam & CommentAnalysis.intent.in_(COMMENT_FILTER_INTENTS[name])


@dataclass(frozen=True)
class CommentQuery:
    """Ask Amplychat's comment filters (get_post_comments, search_comments; TA.4). Every field
    narrows; None leaves it open. Deleted comments are never included. Sentiment, intents and
    topic match analysed comments only (TR-AI-11), spam apart unless ``spam`` says otherwise."""

    post_id: uuid.UUID | None = None
    account_id: uuid.UUID | None = None
    contact_id: uuid.UUID | None = None  # the commenter, once known as a contact
    start: datetime | None = None  # commented_at in [start, end)
    end: datetime | None = None
    q: str | None = None  # the comment's text contains it
    sentiment: str | None = None
    intents: tuple[str, ...] = ()
    topic: str | None = None  # the analysis topic contains it
    spam: bool | None = False  # False: not spam (unanalysed included); True: spam only
    replied: bool | None = None  # a public or private reply from the account


@dataclass(frozen=True)
class FoundComments:
    rows: list[CommentRow]  # newest first, at most the limit
    total: int  # comments matching
    in_scope: int  # comments in the scope (post, account, range, text), analysis filters aside
    pending: int  # of those, still waiting for analysis
    skipped: int  # of those, not analysed (AI analysis off, credits used up, beyond the plan)


def _scope(query: CommentQuery) -> list[ColumnElement[bool]]:
    where: list[ColumnElement[bool]] = [Comment.deleted_at.is_(None)]
    if query.post_id is not None:
        where.append(Comment.media_item_id == query.post_id)
    if query.account_id is not None:
        where.append(Comment.social_account_id == query.account_id)
    if query.contact_id is not None:
        where.append(Comment.contact_id == query.contact_id)
    if query.start is not None:
        where.append(Comment.commented_at >= query.start)
    if query.end is not None:
        where.append(Comment.commented_at < query.end)
    if query.q and query.q.strip():
        where.append(Comment.text.ilike(f"%{escape_like(query.q.strip())}%", escape="\\"))
    if query.replied is not None:
        replied = Comment.our_replied_at.is_not(None) | Comment.private_reply_message_id.is_not(
            None
        )
        where.append(replied if query.replied else ~replied)
    return where


def _analysis_filters(query: CommentQuery) -> list[ColumnElement[bool]]:
    where: list[ColumnElement[bool]] = []
    if query.sentiment is not None:
        where.append(CommentAnalysis.sentiment == query.sentiment)
    if query.intents:
        where.append(CommentAnalysis.intent.in_(query.intents))
    if query.topic and query.topic.strip():
        pattern = f"%{escape_like(query.topic.strip().casefold())}%"
        where.append(func.lower(CommentAnalysis.topic).like(pattern, escape="\\"))
    analysed = bool(where) or query.spam is True
    if query.spam is True:
        where.append(CommentAnalysis.is_spam.is_(True))
    elif query.spam is False:
        # Not spam: analysed as not spam, or (without analysis filters) not analysed yet.
        not_spam = CommentAnalysis.is_spam.is_not(True)
        where.append(not_spam)
    if analysed:
        where.append(Comment.analysis_status == AnalysisStatus.DONE)
    return where


async def find_comments(session: AsyncSession, query: CommentQuery, *, limit: int) -> FoundComments:
    """Comments matching ``query``, newest first, with the counts an answer states (FR-AGT-04,
    FR-AGT-06): how many match, how many are in scope and how many of those aren't analysed."""
    scope = _scope(query)
    joined = (
        select(Comment.id)
        .outerjoin(CommentAnalysis, CommentAnalysis.comment_id == Comment.id)
        .where(*scope, *_analysis_filters(query))
    )
    total = await session.scalar(select(func.count()).select_from(joined.subquery()))
    counts = (
        await session.execute(
            select(
                func.count(),
                func.count().filter(Comment.analysis_status == AnalysisStatus.PENDING),
                func.count().filter(Comment.analysis_status == AnalysisStatus.SKIPPED),
            )
            .select_from(Comment)
            .where(*scope)
        )
    ).one()
    ids = (
        await session.scalars(
            joined.order_by(Comment.commented_at.desc(), Comment.id.desc()).limit(limit)
        )
    ).all()
    rows = {row.comment.id: row for row in await comments_repo.rows_for(session, ids)}
    return FoundComments(
        rows=[rows[i] for i in ids if i in rows],
        total=int(total or 0),
        in_scope=int(counts[0] or 0),
        pending=int(counts[1] or 0),
        skipped=int(counts[2] or 0),
    )


# Instagram's private-reply window (actions.PRIVATE_REPLY_LIMIT): the badge counts what can still be
# answered in every way.
NEEDS_REPLY_WINDOW = timedelta(days=7)


# "Important" (YT4, every platform): worth a person's reply first.
IMPORTANT_LIKES = 10
IMPORTANT_INTENTS = tuple(
    dict.fromkeys(
        COMMENT_FILTER_INTENTS["questions"]
        + COMMENT_FILTER_INTENTS["buying"]
        + ("complaint", "refund")  # a calm complaint is still worth a reply first
    )
)


# C-233: a comment that says something. Letters outside @mentions; about 6 words of English.
SUBSTANCE_LETTERS = 30
REPLY_INTENTS = (*IMPORTANT_INTENTS, "collaboration")
_MARKS = "?\uff1f\u061f"  # the question mark, full-width and Arabic too
_QUESTION = f"[[:alpha:]][^{_MARKS}]*[{_MARKS}]"
# Nothing but emoji, punctuation and the listed words of services/comments/trivial.
_GENERAL = rf"^([^[:alpha:]{_MARKS}0-9]|\m({'|'.join(sorted(trivial.WORDS))})\M)*$"


def _worth_a_reply() -> ColumnElement[bool]:
    """C-233: a question, a wish to buy, a complaint, a collaboration, a negative comment, or one
    that says something (SUBSTANCE_LETTERS); not "loved it", "great story" or emoji. A comment
    the AI hasn't read counts unless it is only general words."""
    body = func.regexp_replace(func.lower(Comment.text), r"@\S+", "", "g")
    letters = func.length(func.regexp_replace(body, "[^[:alpha:]]", "", "g"))
    general = body.regexp_match(_GENERAL)
    analysed = Comment.analysis_status == AnalysisStatus.DONE
    return or_(
        body.regexp_match(_QUESTION),
        ~general & (letters >= SUBSTANCE_LETTERS),
        ~general & ~analysed,
        analysed
        & (CommentAnalysis.intent.in_(REPLY_INTENTS) | (CommentAnalysis.sentiment == "negative")),
    )


def needs_reply_conditions(now: datetime) -> list[ColumnElement[bool]]:
    """The one rule for "needs a reply", on Comment and its (outer-joined) CommentAnalysis: the
    account has not replied to it, publicly or privately (``CommentQuery.replied``; replies made
    in the platform's own app count, services/comments/own_replies), it is worth a reply
    (``_worth_a_reply``), it is not spam, hidden or deleted, and it came in the last 7 days
    (Instagram's private-reply window), so the count is what can still be answered. The nav badge,
    a post's ``needs_reply_count`` and the ``needs_reply`` comment filter all use it."""
    query = CommentQuery(start=now - NEEDS_REPLY_WINDOW, replied=False)
    removed = select(MediaItem.id).where(MediaItem.removed_at.is_not(None))
    return [
        *_scope(query),
        Comment.media_item_id.not_in(removed),  # C-246
        *_analysis_filters(query),
        Comment.hidden.is_(False),
        _worth_a_reply(),
    ]


def important_conditions() -> list[ColumnElement[bool]]:
    """The one rule for "important", on Comment and its (outer-joined) CommentAnalysis: not
    deleted, hidden or spam (unanalysed included) and not replied to, publicly or privately (as
    ``needs_reply_conditions``, without its 7-day window), and either analysed as a question, a
    wish to buy, a complaint or refund, or negative, or liked IMPORTANT_LIKES times or more.
    ``is_important`` is the same rule on one loaded comment; the ``important`` filter,
    ``Comment.important`` and the post's ``stats.important`` all use it."""
    query = CommentQuery(replied=False)
    analysed = Comment.analysis_status == AnalysisStatus.DONE
    signal = (
        analysed
        & (
            CommentAnalysis.intent.in_(IMPORTANT_INTENTS)
            | (CommentAnalysis.sentiment == "negative")
        )
    ) | (Comment.like_count >= IMPORTANT_LIKES)
    return [*_scope(query), *_analysis_filters(query), Comment.hidden.is_(False), signal]


def is_important(comment: Comment, analysis: CommentAnalysis | None) -> bool:
    """``important_conditions`` for one comment and its analysis."""
    if comment.deleted_at is not None or comment.hidden:
        return False
    if comment.our_replied_at is not None or comment.private_reply_message_id is not None:
        return False
    if analysis is not None and analysis.is_spam:
        return False
    if (comment.like_count or 0) >= IMPORTANT_LIKES:
        return True
    return (
        analysis is not None
        and comment.analysis_status == AnalysisStatus.DONE
        and (analysis.intent in IMPORTANT_INTENTS or analysis.sentiment == "negative")
    )


async def comment_counts(session: AsyncSession, *, now: datetime) -> CommentCounts:
    """The Comments nav badge: comments that need a reply, across all posts."""
    needs_reply = await session.scalar(
        select(func.count())
        .select_from(Comment)
        .outerjoin(CommentAnalysis, CommentAnalysis.comment_id == Comment.id)
        .where(*needs_reply_conditions(now))
    )
    return CommentCounts(needs_reply=int(needs_reply or 0))


async def needs_reply_counts(
    session: AsyncSession, post_ids: Sequence[uuid.UUID], *, now: datetime
) -> dict[uuid.UUID, int]:
    """Each post's comments that need a reply (posts with none are left out)."""
    if not post_ids:
        return {}
    rows = await session.execute(
        select(Comment.media_item_id, func.count())
        .select_from(Comment)
        .outerjoin(CommentAnalysis, CommentAnalysis.comment_id == Comment.id)
        .where(Comment.media_item_id.in_(list(post_ids)), *needs_reply_conditions(now))
        .group_by(Comment.media_item_id)
    )
    return {post_id: int(count) for post_id, count in rows.all()}


@dataclass(frozen=True)
class FoundPosts:
    items: list[MediaItem]  # newest first, at most the limit
    total: int


async def find_posts(
    session: AsyncSession,
    *,
    start: datetime | None = None,
    end: datetime | None = None,
    media_types: Sequence[str] | None = None,
    account_id: uuid.UUID | None = None,
    account_ids: Sequence[uuid.UUID] | None = None,
    q: str | None = None,
    limit: int,
) -> FoundPosts:
    """Posts published in [start, end), of these media types (stories only when asked for),
    on one account or on any of ``account_ids`` (an empty list: none), whose caption contains
    ``q``; newest first, and how many match (Ask Social Hood's get_posts, get_latest_post and
    search_posts, TA.4)."""
    where: list[ColumnElement[bool]] = [MediaItem.removed_at.is_(None)]
    if media_types:
        where.append(MediaItem.media_type.in_(list(media_types)))
    else:
        where.append(MediaItem.media_type != MediaType.STORY)
    if start is not None:
        where.append(MediaItem.posted_at >= start)
    if end is not None:
        where.append(MediaItem.posted_at < end)
    if account_id is not None:
        where.append(MediaItem.social_account_id == account_id)
    if account_ids is not None:
        where.append(MediaItem.social_account_id.in_(list(account_ids)))
    if q and q.strip():
        where.append(MediaItem.caption.ilike(f"%{escape_like(q.strip())}%", escape="\\"))
    total = await session.scalar(select(func.count()).select_from(MediaItem).where(*where))
    items = await session.scalars(
        select(MediaItem)
        .where(*where)
        .order_by(MediaItem.posted_at.desc(), MediaItem.id.desc())
        .limit(limit)
    )
    return FoundPosts(items=list(items.all()), total=int(total or 0))


async def list_comments(
    session: AsyncSession,
    post_id: uuid.UUID,
    *,
    comment_filter: CommentFilter,
    cursor: str | None,
    limit: int,
    now: datetime,
) -> CommentList:
    item = await post_or_404(session, post_id)
    rows = await comments_repo.list_for_post(
        session,
        item.id,
        condition=filter_condition(comment_filter, now=now),
        after=decode_cursor(cursor) if cursor else None,
        limit=limit + 1,
    )
    page = rows[:limit]
    last = page[-1].comment if page else None
    return CommentList(
        items=[views.row_out(row) for row in page],
        next_cursor=(
            encode_cursor(last.commented_at, last.id) if len(rows) > limit and last else None
        ),
    )
