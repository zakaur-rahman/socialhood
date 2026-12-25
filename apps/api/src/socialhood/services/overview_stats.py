"""The workspace's headline numbers over a date range: one definition for the weekly digest
(FR-NOT-04, T8.7) and the Home overview (FR-HOME-01, T9.1).

**GET …/overview (T9.1, services/overview.py) builds its metrics on these functions**, so that
"numbers match the overview endpoint" (T8.7's acceptance) holds by construction: the digest is
``compute`` over the Monday to Sunday before it is sent (``week_before``), and the overview over
its range (``days_up_to_today``: 7d or 30d, the local days up to and including today, like the
analytics ranges of C-039), compared with the same number of days before it (``period_before``).
Home's extra numbers live here too: messages today (``messages_received`` over today), the
sentiment splits of messages and comments, and the accounts that need attention. Conversations
needing a reply are the inbox's own count (services/conversations.py ``inbox_counts``).

Ranges are local calendar days in the workspace's time zone (services/analytics/common.py
``date_range``), start included, end excluded. Definitions:

- **Messages received**: customer messages (inbound, source customer) that arrived in the range.
- **A reply** is a business message that reached the customer: outbound, from a person, Auto,
  an automation or the Instagram app (any source; system messages don't count), not failed or
  still queued; its time is when it was sent.
- **Reply rate**: of the conversations where a customer wrote in the range, the share (%) with a
  reply after that customer's first message in the range and before the range ended.
- **Handled by AI**: of those replied conversations, the share whose replies in that span all
  came from Auto or automations.
- **Median first response**: over customer turns that started in the range (a customer message
  whose previous message in the conversation, looking back 30 days, wasn't the customer's), the
  median time to the first reply, counting turns answered before the range ended
  (Response time in §1.2: "median time from inbound message to first reply, any source").
- **Top intents**: analysed customer messages in the range by intent (a member's correction
  wins), most first; "other" and "spam" are left out.
- **Needs you**: open conversations marked "Needs you" now.
- **Unanswered questions**: knowledge gaps open now, asked in the last 30 days, most asked first
  (the Knowledge page's list, FR-KB-06).
- **Story mentions** (GR-07): people who mentioned the account in a story in the range.
- **Conversations from ads and from links** (GR-08, GR-09): conversations that began in the range
  from an ad click or an entry link or QR code.
- **Leads qualified and won** (GR-18): contacts that moved into the stage in the range, each
  counted once (``lead_stage_changes``); a lead that moves back and forward counts once.
- **Comments** and **top posts**: comments made in the range and not deleted; posts ranked by
  them, most first, then the newest post.
- **Message sentiment**: customer messages received in the range, by their analysis's sentiment
  (a member's correction wins). Spam (the intent, correction winning) is counted apart and
  messages without an analysis are reported as such, never guessed; positive + neutral +
  negative are the analysed messages that are not spam, and the shares are of that sum.
- **Comment sentiment**: the analytics distribution for the same days (services/analytics/
  sentiment.py; C-039): comments made in the range and not deleted, spam apart.
- **Accounts needing attention**: connected accounts that need reconnecting or are in error.
Percentages are 0 to 100 with one decimal, None when there is nothing to divide.

Home only (the digest doesn't read these; C-065):

- **Accounts connected**: active accounts, and their platforms.
- **Latest question**: the open knowledge gap asked most recently (in the 30 days), with the
  customer's newest example message and its conversation, when the gap has one (a comment's
  automation reply records none; a deleted message is skipped).
- **Engagement rate** of a post: (likes + comments + shares + saves) / reach in % (the
  analytics definition, services/analytics/stats.py), from its latest metric snapshot captured
  in the range that has reach and all four counts; posts without one have none. The most
  commented posts' rate is the mean of those that have one, with how many that is.
"""

from __future__ import annotations

import uuid
from dataclasses import asdict, dataclass, field
from datetime import date, datetime, time, timedelta
from typing import Any

from sqlalchemy import (
    ColumnElement,
    and_,
    case,
    exists,
    extract,
    func,
    literal,
    literal_column,
    not_,
    or_,
    select,
)
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import aliased

from socialhood.db.tenancy import require_workspace
from socialhood.models.ai import GapStatus, KnowledgeGap, MessageAnalysis, Sentiment
from socialhood.models.analytics import PostMetricSnapshot
from socialhood.models.automations import Automation, AutomationRun, AutomationRunStep, Comment
from socialhood.models.connections import AccountStatus, SocialAccount
from socialhood.models.contacts import LeadStage, LeadStageChange
from socialhood.models.inbox import (
    Contact,
    Conversation,
    ConversationStatus,
    Direction,
    Message,
    MessageSource,
    MessageStatus,
)
from socialhood.models.media import MediaItem
from socialhood.platforms.capabilities import Capability
from socialhood.repositories import knowledge as knowledge_repo
from socialhood.repositories import social_accounts as social_accounts_repo
from socialhood.services.analytics.common import DateRange, View, date_range, local_day_index, zone
from socialhood.services.analytics.sentiment import sentiment_distribution
from socialhood.services.analytics.stats import engagement_rate
from socialhood.services.knowledge import gaps

REPLY_SOURCES = (
    MessageSource.HUMAN,
    MessageSource.AI_AUTO,
    MessageSource.AUTOMATION,
    MessageSource.NATIVE_APP,
)
AI_SOURCES = (MessageSource.AI_AUTO, MessageSource.AUTOMATION)
REACHED = (MessageStatus.SENT, MessageStatus.DELIVERED, MessageStatus.READ)
LEFT_OUT_INTENTS = ("other", "spam")
SPAM_INTENT = "spam"
NEEDS_ATTENTION = (AccountStatus.NEEDS_RECONNECT, AccountStatus.ERROR)
TURN_LOOKBACK = timedelta(days=30)
TOP_N = 3


# ---------------------------------------------------------------- ranges


def days_up_to_today(timezone: str, now: datetime, days: int) -> DateRange:
    """The ``days`` local days ending today (the overview's 7d and 30d)."""
    today = now.astimezone(zone(timezone)).date()
    return date_range(timezone, now, today - timedelta(days=days - 1), today)


def period_before(timezone: str, span: DateRange) -> DateRange:
    """The same number of local days just before ``span`` (the overview's comparison). Local
    midnight to local midnight, so a daylight-saving change makes it an hour longer or shorter."""
    tz = zone(timezone)
    days = (span.until - span.since).days + 1
    since = span.since - timedelta(days=days)
    return DateRange(
        since=since,
        until=span.since - timedelta(days=1),
        start=datetime.combine(since, time.min, tzinfo=tz),
        end=datetime.combine(span.since, time.min, tzinfo=tz),
    )


def week_before(timezone: str, week_start: date) -> DateRange:
    """Monday to Sunday before ``week_start`` (a Monday), in the workspace's time zone: what
    the digest sent that Monday covers. Across a daylight-saving change the span is 167 or 169
    hours: local midnight to local midnight."""
    tz = zone(timezone)
    since = week_start - timedelta(days=7)
    return DateRange(
        since=since,
        until=week_start - timedelta(days=1),
        start=datetime.combine(since, time.min, tzinfo=tz),
        end=datetime.combine(week_start, time.min, tzinfo=tz),
    )


# ---------------------------------------------------------------- results


@dataclass(frozen=True)
class IntentCount:
    intent: str
    count: int


@dataclass(frozen=True)
class QuestionCount:
    topic: str
    asked: int


@dataclass(frozen=True)
class PostComments:
    post_id: uuid.UUID
    caption: str | None
    permalink: str | None
    media_type: str
    posted_at: datetime
    comments: int


@dataclass(frozen=True)
class InboxStats:
    messages_received: int
    conversations: int  # conversations where a customer wrote in the range
    conversations_replied: int
    handled_by_ai: int  # replied conversations answered only by Auto or automations
    first_responses: int  # customer turns in the median
    median_first_response_s: int | None

    @property
    def reply_rate(self) -> float | None:
        return pct(self.conversations_replied, self.conversations)

    @property
    def handled_by_ai_rate(self) -> float | None:
        return pct(self.handled_by_ai, self.conversations_replied)


@dataclass(frozen=True)
class OverviewStats:
    since: date
    until: date
    inbox: InboxStats
    top_intents: list[IntentCount] = field(default_factory=list)
    comments_received: int = 0
    top_posts: list[PostComments] = field(default_factory=list)
    needs_you: int = 0
    open_questions: int = 0
    top_questions: list[QuestionCount] = field(default_factory=list)
    story_mentions: int = 0
    conversations_from_ads: int = 0
    conversations_from_links: int = 0
    leads_qualified: int = 0
    leads_won: int = 0
    captures: int = 0

    @property
    def active(self) -> bool:
        """Anything to report: messages, comments, or conversations waiting for a person."""
        return bool(self.inbox.messages_received or self.comments_received or self.needs_you)

    def to_json(self) -> dict[str, Any]:
        """A JSON object (weekly_digests.stats, the digest email's data)."""
        inbox = self.inbox
        return {
            "since": self.since.isoformat(),
            "until": self.until.isoformat(),
            "messages_received": inbox.messages_received,
            "conversations": inbox.conversations,
            "conversations_replied": inbox.conversations_replied,
            "reply_rate": inbox.reply_rate,
            "handled_by_ai": inbox.handled_by_ai,
            "handled_by_ai_rate": inbox.handled_by_ai_rate,
            "first_responses": inbox.first_responses,
            "median_first_response_s": inbox.median_first_response_s,
            "top_intents": [asdict(item) for item in self.top_intents],
            "comments_received": self.comments_received,
            "top_posts": [
                {
                    **asdict(post),
                    "post_id": str(post.post_id),
                    "posted_at": post.posted_at.isoformat(),
                }
                for post in self.top_posts
            ],
            "needs_you": self.needs_you,
            "open_questions": self.open_questions,
            "top_questions": [asdict(item) for item in self.top_questions],
            "story_mentions": self.story_mentions,
            "conversations_from_ads": self.conversations_from_ads,
            "conversations_from_links": self.conversations_from_links,
            "leads_qualified": self.leads_qualified,
            "leads_won": self.leads_won,
            "captures": self.captures,
        }


@dataclass(frozen=True)
class SentimentSplit:
    total: int  # messages or comments in the range
    analysed: int  # of them, with an analysis
    positive: int  # analysed and not spam
    neutral: int
    negative: int
    spam: int

    def share(self, part: int) -> float | None:
        """A share of the analysed, non-spam total (positive + neutral + negative)."""
        return pct(part, self.positive + self.neutral + self.negative)


@dataclass(frozen=True)
class AccountAttention:
    account_id: uuid.UUID
    platform: str
    username: str | None
    status: str  # needs_reconnect or error


@dataclass(frozen=True)
class LatestQuestion:
    gap_id: uuid.UUID
    topic: str
    question: str  # the newest example message's text, else the topic
    asked: int
    last_seen_at: datetime
    conversation_id: uuid.UUID | None
    message_id: uuid.UUID | None


@dataclass(frozen=True)
class Engagement:
    rate: float  # mean of the posts' rates, 0-100 with two decimals
    posts: int  # posts with a rate


def pct(part: int, whole: int) -> float | None:
    return round(part / whole * 100, 1) if whole else None


# ---------------------------------------------------------------- queries


def _customer(m: type[Message] | Any) -> ColumnElement[bool]:
    return and_(m.direction == Direction.INBOUND, m.source == MessageSource.CUSTOMER)


def _reply(m: type[Message] | Any) -> ColumnElement[bool]:
    return and_(
        m.direction == Direction.OUTBOUND,
        m.source.in_(REPLY_SOURCES),
        or_(m.status.is_(None), m.status.in_(REACHED)),
    )


def _reply_at(m: type[Message] | Any) -> ColumnElement[datetime]:
    return func.coalesce(m.sent_at, m.occurred_at)


def _received_in(
    ws: uuid.UUID, span: DateRange, account_id: uuid.UUID | None = None
) -> ColumnElement[bool]:
    """Customer messages that arrived in the range (on one account's with ``account_id``)."""
    where = and_(
        Message.workspace_id == ws,
        _customer(Message),
        Message.occurred_at >= span.start,
        Message.occurred_at < span.end,
    )
    if account_id is not None:
        where = and_(where, Message.social_account_id == account_id)
    return where


async def messages_received(
    session: AsyncSession, span: DateRange, account_id: uuid.UUID | None = None
) -> int:
    """Messages received: Home's "Messages today" is this over today."""
    ws = require_workspace()
    return int(
        await session.scalar(
            select(func.count()).select_from(Message).where(_received_in(ws, span, account_id))
        )
        or 0
    )


async def inbox_stats(
    session: AsyncSession, span: DateRange, account_id: uuid.UUID | None = None
) -> InboxStats:
    ws = require_workspace()
    start, end = span.start, span.end
    in_range = _received_in(ws, span, account_id)

    # Reply rate and handled by AI, per conversation.
    firsts = (
        select(
            Message.conversation_id.label("conv"),
            func.min(Message.occurred_at).label("first_at"),
            func.count().label("messages"),
        )
        .where(in_range)
        .group_by(Message.conversation_id)
        .cte("firsts")
    )
    reply = aliased(Message)
    after_first = and_(
        reply.workspace_id == ws,
        reply.conversation_id == firsts.c.conv,
        _reply(reply),
        _reply_at(reply) >= firsts.c.first_at,
        _reply_at(reply) < end,
    )
    replied = exists().where(after_first)
    by_person = exists().where(after_first, reply.source.not_in(AI_SOURCES))
    counts = (
        await session.execute(
            select(
                func.count(),
                func.count().filter(replied),
                func.count().filter(and_(replied, not_(by_person))),
                func.coalesce(func.sum(firsts.c.messages), 0),
            ).select_from(firsts)
        )
    ).one()

    # First responses, per customer turn.
    who = case((_customer(Message), literal("c")), else_=literal("b"))
    at = case((_customer(Message), Message.occurred_at), else_=_reply_at(Message))
    touched = select(Message.conversation_id).where(in_range).distinct()
    stream = (
        select(Message.conversation_id.label("conv"), at.label("at"), who.label("who"))
        .where(
            Message.workspace_id == ws,
            Message.conversation_id.in_(touched),
            or_(_customer(Message), _reply(Message)),
            Message.occurred_at >= start - TURN_LOOKBACK,
            at < end,
        )
        .cte("stream")
    )
    # Both windows read each conversation once: looking the reply up per turn compared every turn
    # with every message, which took over ten seconds a week for a busy inbox.
    marked = select(
        stream.c.at,
        stream.c.who,
        func.lag(stream.c.who).over(partition_by=stream.c.conv, order_by=stream.c.at).label("prev"),
        func.min(stream.c.at)
        .filter(stream.c.who == "b")
        .over(partition_by=stream.c.conv, order_by=stream.c.at, groups=(1, None))
        .label("reply_at"),  # the first reply strictly after this message
    ).cte("marked")
    waits = (
        select(extract("epoch", marked.c.reply_at - marked.c.at).label("wait"))
        .where(
            marked.c.who == "c",
            or_(marked.c.prev.is_(None), marked.c.prev == "b"),
            marked.c.at >= start,
        )
        .subquery()
    )
    median, answered = (
        await session.execute(
            select(
                func.percentile_cont(0.5).within_group(waits.c.wait),
                func.count(waits.c.wait),
            )
        )
    ).one()
    return InboxStats(
        messages_received=int(counts[3]),
        conversations=int(counts[0]),
        conversations_replied=int(counts[1]),
        handled_by_ai=int(counts[2]),
        first_responses=int(answered),
        median_first_response_s=round(float(median)) if median is not None else None,
    )


async def top_intents(
    session: AsyncSession, span: DateRange, n: int = TOP_N, account_id: uuid.UUID | None = None
) -> list[IntentCount]:
    ws = require_workspace()
    on_account = (
        Message.social_account_id == account_id if account_id is not None else literal(True)
    )
    intent = func.coalesce(MessageAnalysis.corrected_intent, MessageAnalysis.intent)
    count = func.count()
    rows = await session.execute(
        select(intent.label("intent"), count.label("n"))
        .select_from(MessageAnalysis)
        .join(Message, Message.id == MessageAnalysis.message_id)
        .where(
            MessageAnalysis.workspace_id == ws,
            Message.workspace_id == ws,
            Message.occurred_at >= span.start,
            Message.occurred_at < span.end,
            intent.not_in(LEFT_OUT_INTENTS),
            on_account,
        )
        .group_by(intent)
        .order_by(count.desc(), intent)
        .limit(n)
    )
    return [IntentCount(intent=row.intent, count=int(row.n)) for row in rows]


def _comments_in(
    ws: uuid.UUID, span: DateRange, account_id: uuid.UUID | None = None
) -> ColumnElement[bool]:
    where = and_(
        Comment.workspace_id == ws,
        Comment.deleted_at.is_(None),
        Comment.commented_at >= span.start,
        Comment.commented_at < span.end,
    )
    if account_id is not None:
        where = and_(where, Comment.social_account_id == account_id)
    return where


async def comments_received(
    session: AsyncSession, span: DateRange, account_id: uuid.UUID | None = None
) -> int:
    ws = require_workspace()
    return int(
        await session.scalar(
            select(func.count()).select_from(Comment).where(_comments_in(ws, span, account_id))
        )
        or 0
    )


async def conversations_by_entry(
    session: AsyncSession, span: DateRange, account_id: uuid.UUID | None = None
) -> dict[str, int]:
    """GR-08, GR-09: conversations that began in the range, by how they began (``ad`` and
    ``link``; conversations from before GR-01 have no entry and are not counted)."""
    rows = await session.execute(
        select(Conversation.entry_source, func.count())
        .where(
            Conversation.workspace_id == require_workspace(),
            Conversation.entry_at >= span.start,
            Conversation.entry_at < span.end,
            Conversation.entry_source.in_(("ad", "link")),
            Conversation.social_account_id == account_id
            if account_id is not None
            else literal(True),
        )
        .group_by(Conversation.entry_source)
    )
    return {str(source): int(count) for source, count in rows.all()}


async def story_mentions_received(
    session: AsyncSession, span: DateRange, account_id: uuid.UUID | None = None
) -> int:
    """GR-07: story mentions in the range."""
    from socialhood.repositories import story_mentions

    return await story_mentions.count_between(session, span.start, span.end, account_id)


async def captures_received(
    session: AsyncSession, span: DateRange, account_id: uuid.UUID | None = None
) -> int:
    """GR-14: answers a flow's question step (``ask``) took in the range. The stored source of
    truth is the step log: an ask step's row gets an ``answer`` only when the answer was accepted
    and saved (a skipped question has ``skipped`` instead), the same predicate the flow funnel
    counts. It is dated by when the row last changed, which is when the answer was taken; a
    consent follow-up a few minutes later can move it, never into another week in practice.
    ``lead.captured`` events are not counted: they exist only for workspaces with an endpoint.
    For one account: the runs of that account's automations."""
    on_account = (
        AutomationRunStep.run_id.in_(
            select(AutomationRun.id)
            .join(Automation, Automation.id == AutomationRun.automation_id)
            .where(Automation.social_account_id == account_id)
        )
        if account_id is not None
        else literal(True)
    )
    count = await session.scalar(
        select(func.count())
        .select_from(AutomationRunStep)
        .where(
            on_account,
            AutomationRunStep.kind == "ask",
            func.jsonb_exists(AutomationRunStep.detail, "answer"),
            AutomationRunStep.updated_at >= span.start,
            AutomationRunStep.updated_at < span.end,
        )
    )
    return int(count or 0)


async def leads_moved(
    session: AsyncSession, span: DateRange, account_id: uuid.UUID | None = None
) -> tuple[int, int]:
    """GR-18: contacts that moved into ``qualified`` and into ``won`` in the range, each contact
    once per stage (the contacts of one account with ``account_id``)."""
    on_account = (
        LeadStageChange.contact_id.in_(
            select(Contact.id).where(Contact.social_account_id == account_id)
        )
        if account_id is not None
        else literal(True)
    )
    rows = await session.execute(
        select(LeadStageChange.to_stage, func.count(func.distinct(LeadStageChange.contact_id)))
        .where(
            LeadStageChange.workspace_id == require_workspace(),
            LeadStageChange.created_at >= span.start,
            LeadStageChange.created_at < span.end,
            LeadStageChange.to_stage.in_((LeadStage.QUALIFIED, LeadStage.WON)),
            on_account,
        )
        .group_by(LeadStageChange.to_stage)
    )
    found = {str(stage): int(n) for stage, n in rows.all()}
    return found.get(LeadStage.QUALIFIED, 0), found.get(LeadStage.WON, 0)


async def comments(
    session: AsyncSession, span: DateRange, n: int = TOP_N, account_id: uuid.UUID | None = None
) -> tuple[int, list[PostComments]]:
    """Comments made in the range, and the ``n`` posts with the most of them."""
    ws = require_workspace()
    scope = _comments_in(ws, span, account_id)
    total = await comments_received(session, span, account_id)
    if not total:
        return 0, []
    count = func.count(Comment.id)
    rows = await session.execute(
        select(
            MediaItem.id,
            MediaItem.caption,
            MediaItem.permalink,
            MediaItem.media_type,
            MediaItem.posted_at,
            count.label("n"),
        )
        .join(Comment, Comment.media_item_id == MediaItem.id)
        .where(scope, MediaItem.workspace_id == ws)
        .group_by(MediaItem.id)
        .order_by(count.desc(), MediaItem.posted_at.desc(), MediaItem.id)
        .limit(n)
    )
    return total, [
        PostComments(
            post_id=row.id,
            caption=row.caption,
            permalink=row.permalink,
            media_type=row.media_type,
            posted_at=row.posted_at,
            comments=int(row.n),
        )
        for row in rows
    ]


async def needs_you(session: AsyncSession, account_id: uuid.UUID | None = None) -> int:
    ws = require_workspace()
    on_account = (
        Conversation.social_account_id == account_id if account_id is not None else literal(True)
    )
    return int(
        await session.scalar(
            select(func.count())
            .select_from(Conversation)
            .where(
                Conversation.workspace_id == ws,
                Conversation.status == ConversationStatus.OPEN,
                Conversation.needs_human.is_(True),
                Conversation.snoozed_until.is_(None),  # GR-45: as the inbox counts
                on_account,
            )
        )
        or 0
    )


async def message_sentiment(session: AsyncSession, span: DateRange) -> SentimentSplit:
    ws = require_workspace()
    sentiment = func.coalesce(MessageAnalysis.corrected_sentiment, MessageAnalysis.sentiment)
    is_spam = func.coalesce(MessageAnalysis.corrected_intent, MessageAnalysis.intent) == SPAM_INTENT
    analysed = func.count(MessageAnalysis.id)

    def clean(name: Sentiment) -> ColumnElement[int]:
        return analysed.filter(and_(not_(is_spam), sentiment == name.value))

    row = (
        await session.execute(
            select(
                func.count(Message.id),
                analysed,
                clean(Sentiment.POSITIVE),
                clean(Sentiment.NEUTRAL),
                clean(Sentiment.NEGATIVE),
                analysed.filter(is_spam),
            )
            .select_from(Message)
            .outerjoin(
                MessageAnalysis,
                and_(
                    MessageAnalysis.message_id == Message.id,
                    MessageAnalysis.workspace_id == ws,
                ),
            )
            .where(_received_in(ws, span))
        )
    ).one()
    total, done, positive, neutral, negative, spam = (int(v or 0) for v in row)
    return SentimentSplit(total, done, positive, neutral, negative, spam)


def _no_capabilities(acct: SocialAccount) -> frozenset[Capability]:
    return frozenset()  # the sentiment distribution reads no insights


async def comment_sentiment(
    session: AsyncSession, span: DateRange, *, timezone: str, now: datetime
) -> SentimentSplit:
    """``span`` must be local days in ``timezone`` (``days_up_to_today``, ``period_before``):
    the analytics distribution is asked for the same days."""
    dist = await sentiment_distribution(
        session, View(timezone, now, _no_capabilities), since=span.since, until=span.until
    )
    return SentimentSplit(
        dist.total, dist.analysed, dist.positive, dist.neutral, dist.negative, dist.spam
    )


async def accounts_needing_attention(session: AsyncSession) -> list[AccountAttention]:
    ws = require_workspace()
    rows = await session.execute(
        select(
            SocialAccount.id, SocialAccount.platform, SocialAccount.username, SocialAccount.status
        )
        .where(SocialAccount.workspace_id == ws, SocialAccount.status.in_(NEEDS_ATTENTION))
        .order_by(SocialAccount.connected_at, SocialAccount.id)
    )
    return [
        AccountAttention(
            account_id=row.id, platform=row.platform, username=row.username, status=row.status
        )
        for row in rows
    ]


async def accounts_connected(session: AsyncSession) -> tuple[int, list[str]]:
    """Active accounts, and their platforms (Instagram first). A website chat that is off or has no
    website yet isn't a connected channel (C-150)."""
    ws = require_workspace()
    rows = (
        await session.execute(
            select(SocialAccount.platform, func.count())
            .where(
                SocialAccount.workspace_id == ws,
                SocialAccount.status == AccountStatus.ACTIVE,
                social_accounts_repo.counts_as_channel(),
            )
            .group_by(SocialAccount.platform)
            .order_by(SocialAccount.platform)
        )
    ).all()
    return sum(int(n) for _, n in rows), [str(platform) for platform, _ in rows]


async def latest_question(session: AsyncSession, *, now: datetime) -> LatestQuestion | None:
    """The open gap asked most recently in the 30 days, with where it came from."""
    gap = await session.scalar(
        select(KnowledgeGap)
        .where(
            KnowledgeGap.workspace_id == require_workspace(),
            KnowledgeGap.status == GapStatus.OPEN,
            KnowledgeGap.last_seen_at >= now - gaps.WINDOW,
        )
        .order_by(KnowledgeGap.last_seen_at.desc(), KnowledgeGap.id)
        .limit(1)
    )
    if gap is None:
        return None
    ids = list(gap.example_message_ids or [])  # newest first
    found = await knowledge_repo.messages_by_id(session, ids)
    source = next(
        (found[i] for i in ids if i in found and found[i].deleted_at is None),
        None,
    )
    text = " ".join((source.text or "").split()) if source is not None else ""
    return LatestQuestion(
        gap_id=gap.id,
        topic=gap.topic,
        question=text or gap.topic,
        asked=gap.occurrences,
        last_seen_at=gap.last_seen_at,
        conversation_id=source.conversation_id if source is not None else None,
        message_id=source.id if source is not None else None,
    )


async def engagement_rates(
    session: AsyncSession, post_ids: list[uuid.UUID], span: DateRange
) -> dict[uuid.UUID, float]:
    """Each post's engagement rate from its latest snapshot captured in the range that has one."""
    if not post_ids:
        return {}
    snaps = await session.scalars(
        select(PostMetricSnapshot)
        .where(
            PostMetricSnapshot.workspace_id == require_workspace(),
            PostMetricSnapshot.media_item_id.in_(post_ids),
            PostMetricSnapshot.captured_at >= span.start,
            PostMetricSnapshot.captured_at < span.end,
        )
        .order_by(PostMetricSnapshot.captured_at.desc(), PostMetricSnapshot.id)
    )
    rates: dict[uuid.UUID, float] = {}
    for snap in snaps.all():
        if snap.media_item_id in rates:
            continue
        values = {
            k: v
            for k, v in (snap.metrics or {}).items()
            if isinstance(v, int) and not isinstance(v, bool)
        }
        rate = engagement_rate(values)
        if rate is not None:
            rates[snap.media_item_id] = rate
    return rates


def mean_engagement(rates: list[float]) -> Engagement | None:
    return Engagement(round(sum(rates) / len(rates), 2), len(rates)) if rates else None


async def unanswered_questions(
    session: AsyncSession, *, now: datetime, n: int = TOP_N
) -> tuple[int, list[QuestionCount]]:
    open_count = await gaps.count_open(session, now=now)
    if not open_count:
        return 0, []
    rows = await knowledge_repo.list_gaps(
        session, status=GapStatus.OPEN, since=now - gaps.WINDOW, limit=n
    )
    return open_count, [QuestionCount(topic=row.topic, asked=row.occurrences) for row in rows]


async def compute(
    session: AsyncSession,
    *,
    span: DateRange,
    now: datetime,
    account_id: uuid.UUID | None = None,
) -> OverviewStats:
    """Every number for the current workspace (or one account of it): flows over ``span``, states
    as of ``now``. Knowledge-gap questions belong to the workspace, so an account's figures leave
    them out (0 and none)."""
    received, posts = await comments(session, span, account_id=account_id)
    open_count, questions = (
        (0, []) if account_id is not None else await unanswered_questions(session, now=now)
    )
    entries = await conversations_by_entry(session, span, account_id)
    qualified, won = await leads_moved(session, span, account_id)
    return OverviewStats(
        since=span.since,
        until=span.until,
        inbox=await inbox_stats(session, span, account_id),
        top_intents=await top_intents(session, span, account_id=account_id),
        comments_received=received,
        top_posts=posts,
        needs_you=await needs_you(session, account_id),
        open_questions=open_count,
        top_questions=questions,
        story_mentions=await story_mentions_received(session, span, account_id),
        conversations_from_ads=entries.get("ad", 0),
        conversations_from_links=entries.get("link", 0),
        leads_qualified=qualified,
        leads_won=won,
        captures=await captures_received(session, span, account_id),
    )


# ---------------------------------------------------------------- per account


async def counts_by_account_week(
    session: AsyncSession, timezone: str, span: DateRange
) -> dict[date, dict[uuid.UUID, dict[str, float]]]:
    """The range's counts for every account and every Monday to Sunday week in it, five queries
    however many accounts and weeks there are (grouped by account and by the workspace's local
    week in the database): ``messages_received``, ``conversations`` (people who wrote in),
    ``comments_received``, ``replies_sent`` (people, AI and automations: the reply rate's own
    definition) and ``automation_runs``. A count an account has none of in a week is absent;
    callers read it as 0. The span should start on a Monday."""
    ws = require_workspace()
    out: dict[date, dict[uuid.UUID, dict[str, float]]] = {}
    mondays = [span.since + timedelta(days=i) for i in range(0, (span.until - span.since).days, 7)]

    def week_of(column: Any) -> Any:
        # One labelled expression, grouped by its label: separate copies would carry separate bind
        # parameters and Postgres would not see them as the same expression.
        return local_day_index(column, mondays, timezone).label("week")

    def add(key: str, rows: Any) -> None:
        for week, account, n in rows:
            if account is not None:
                out.setdefault(mondays[week - 1], {}).setdefault(account, {})[key] = float(n)

    received_at = Message.occurred_at
    in_range = _received_in(ws, span)
    add(
        "messages_received",
        await session.execute(
            select(week_of(received_at), Message.social_account_id, func.count())
            .where(in_range)
            .group_by(literal_column("week"), Message.social_account_id)
        ),
    )
    add(
        "conversations",
        await session.execute(
            select(
                week_of(received_at),
                Message.social_account_id,
                func.count(func.distinct(Message.conversation_id)),
            )
            .where(in_range)
            .group_by(literal_column("week"), Message.social_account_id)
        ),
    )
    add(
        "comments_received",
        await session.execute(
            select(week_of(Comment.commented_at), Comment.social_account_id, func.count())
            .where(_comments_in(ws, span))
            .group_by(literal_column("week"), Comment.social_account_id)
        ),
    )
    sent_at = _reply_at(Message)
    add(
        "replies_sent",
        await session.execute(
            select(week_of(sent_at), Message.social_account_id, func.count())
            .where(
                Message.workspace_id == ws,
                _reply(Message),
                sent_at >= span.start,
                sent_at < span.end,
            )
            .group_by(literal_column("week"), Message.social_account_id)
        ),
    )
    add(
        "automation_runs",
        await session.execute(
            select(week_of(AutomationRun.created_at), Automation.social_account_id, func.count())
            .select_from(AutomationRun)
            .join(Automation, Automation.id == AutomationRun.automation_id)
            .where(
                AutomationRun.workspace_id == ws,
                AutomationRun.created_at >= span.start,
                AutomationRun.created_at < span.end,
            )
            .group_by(literal_column("week"), Automation.social_account_id)
        ),
    )
    return out
