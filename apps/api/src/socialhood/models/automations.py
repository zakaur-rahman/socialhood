"""Keyword automations (§5.6; FR-AUT-01…20) and the comments they answer (§5.6 comments; stored
from P4, analysed from P6)."""

from __future__ import annotations

import uuid
from datetime import datetime
from enum import StrEnum
from typing import Any

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    SmallInteger,
    Text,
    UniqueConstraint,
)
from sqlalchemy import text as sql
from sqlalchemy.dialects.postgresql import ARRAY, JSONB
from sqlalchemy.orm import Mapped, mapped_column

from socialhood.db.base import Base, CreatedAtMixin, IdMixin, TimestampMixin
from socialhood.db.tenancy import TenantScoped
from socialhood.models.identity import _in


class AutomationStatus(StrEnum):
    DRAFT = "draft"
    ACTIVE = "active"
    PAUSED = "paused"


class Trigger(StrEnum):
    DM_KEYWORD = "dm_keyword"
    COMMENT_KEYWORD = "comment_keyword"
    COMMENT_ANY = "comment_any"
    STORY_REPLY = "story_reply"  # GR-06: a DM that replies to one of the account's stories
    STORY_MENTION = "story_mention"  # GR-07: someone mentioned the account in their story
    ENTRY_LINK = "entry_link"  # GR-08: a DM opened from one of the account's entry links
    AD_CLICK = "ad_click"  # GR-09: a DM opened from an ad (click to Instagram DM)
    ICE_BREAKER = "ice_breaker"  # GR-11: someone tapped one of the account's conversation starters
    FIRST_MESSAGE = "first_message"  # GR-12: a contact's first DM to the account (a welcome)
    DEFAULT_REPLY = "default_reply"  # GR-12: a DM nothing else answered, while AI is off


class HoursCondition(StrEnum):
    INSIDE = "inside"  # GR-22: runs only while the account is open
    OUTSIDE = "outside"  # GR-22: runs only while it is closed


class MatchMode(StrEnum):
    WORD = "word"
    EXACT = "exact"
    CONTAINS = "contains"


class AutomationAction(StrEnum):
    SEND_MESSAGE = "send_message"
    AI_REPLY = "ai_reply"


class SurgeOrder(StrEnum):
    OLDEST_FIRST = "oldest_first"
    NEWEST_FIRST = "newest_first"
    PUBLIC_ONLY = "public_only"


class PostScope(StrEnum):
    ALL = "all"
    SELECTED = "selected"
    NEXT_POST = "next_post"


class CommentSurface(StrEnum):
    """Where a comment trigger listens (GR-10): on posts and Reels, on Lives, or on both."""

    POSTS = "posts"
    LIVE = "live"
    BOTH = "both"


class RunResult(StrEnum):
    QUEUED = "queued"  # waiting in the account's private-reply queue (TR-JOB-07)
    SENT = "sent"
    PARTIAL = "partial"  # one of the private and public replies failed
    FAILED = "failed"
    SKIPPED_COOLDOWN = "skipped_cooldown"
    SKIPPED_EXPIRED = "skipped_expired"  # the comment passed Instagram's 7-day limit
    ESCALATED = "escalated"  # an AI reply could not answer from knowledge (P5)
    # Tap first (FR-AUT-21): the opening went out; the message follows their tap or reply.
    AWAITING_REPLY = "awaiting_reply"
    # The account is read-only after a downgrade (FR-BIL-07): nothing was sent.
    SKIPPED_READ_ONLY = "skipped_read_only"


class FlowState(StrEnum):
    """Where a flow run is (GR-03; services/automations/engine)."""

    SENDING = "sending"  # step_id's message is on its way; the run goes on once it's delivered
    REPLYING = "replying"  # step_id waits for their answer (a quick reply or a question)
    NEXT = "next"  # step_id runs next (the continue job)
    DELAYING = "delaying"  # step_id runs at wait_until
    DONE = "done"


class StepStatus(StrEnum):
    SENT = "sent"  # its message was handed to the send pipeline
    WAITING = "waiting"  # its message was delivered; waiting for their answer
    DONE = "done"
    FAILED = "failed"


class AnalysisStatus(StrEnum):
    PENDING = "pending"
    DONE = "done"
    SKIPPED = "skipped"


class Automation(IdMixin, TimestampMixin, TenantScoped, Base):
    __tablename__ = "automations"

    social_account_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("social_accounts.id", ondelete="CASCADE")
    )
    name: Mapped[str] = mapped_column(Text, server_default=sql("'Untitled automation'"))
    status: Mapped[str] = mapped_column(Text, server_default=sql("'draft'"))
    trigger: Mapped[str | None] = mapped_column(Text)
    match_mode: Mapped[str] = mapped_column(Text, server_default=sql("'word'"))
    action: Mapped[str | None] = mapped_column(Text)
    message_text: Mapped[str | None] = mapped_column(Text)
    ai_instructions: Mapped[str | None] = mapped_column(Text)
    public_reply_texts: Mapped[list[str]] = mapped_column(ARRAY(Text), server_default=sql("'{}'"))
    message_buttons: Mapped[list[dict[str, Any]]] = mapped_column(
        JSONB, server_default=sql("'[]'::jsonb")
    )
    message_media_asset_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("media_assets.id", ondelete="SET NULL")
    )
    template_key: Mapped[str | None] = mapped_column(Text)
    starts_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    ends_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    surge_order: Mapped[str] = mapped_column(Text, server_default=sql("'oldest_first'"))
    post_scope: Mapped[str] = mapped_column(Text, server_default=sql("'all'"))
    # GR-10, comment triggers: posts (post_scope applies), the account's Lives, or both. Live
    # comments ignore post_scope; a Live-only automation keeps post_scope "all".
    comment_surface: Mapped[str] = mapped_column(Text, server_default=sql("'posts'"))
    cooldown_hours: Mapped[int] = mapped_column(SmallInteger, server_default=sql("24"))
    # GR-22: run only inside or only outside the account's business hours (None: any time).
    hours_condition: Mapped[str | None] = mapped_column(Text)
    # Tap first (FR-AUT-21, comment triggers): the private reply is this opening text with a
    # quick-reply button; the message above follows their tap or reply.
    confirm_first: Mapped[bool] = mapped_column(Boolean, server_default=sql("false"))
    opening_text: Mapped[str | None] = mapped_column(Text)
    opening_button: Mapped[str | None] = mapped_column(Text)
    # Follow nudge (FR-AUT-22): after the message, a line for people who don't follow the account.
    # The message is never held back (Meta's Spam standard forbids follow-gating).
    follow_nudge: Mapped[bool] = mapped_column(Boolean, server_default=sql("false"))
    follow_nudge_text: Mapped[str | None] = mapped_column(Text)
    priority: Mapped[int] = mapped_column(Integer, server_default=sql("100"))
    # GR-06, story_reply with post_scope "selected": the platform ids of the chosen stories (empty
    # means any story). A story lasts 24 hours, so a chosen story stops matching once it expires.
    story_ids: Mapped[list[str]] = mapped_column(ARRAY(Text), server_default=sql("'{}'"))
    # GR-09, ad_click with post_scope "selected": the ids of the chosen ads, typed by hand (empty
    # means any ad). Listing the account's ads would need ads_read, which is not requested.
    ad_ids: Mapped[list[str]] = mapped_column(ARRAY(Text), server_default=sql("'{}'"))
    # GR-15: send link buttons through our tracked redirect (/l/<code>) so clicks show on the
    # step's funnel. Off: the raw link.
    track_links: Mapped[bool] = mapped_column(Boolean, server_default=sql("true"))
    # GR-06: also send Instagram's heart sticker to the story reply, ahead of the message.
    story_heart: Mapped[bool] = mapped_column(Boolean, server_default=sql("false"))
    # GR-03: the automation_flows version it runs, when it was saved as a flow. None: its flow is
    # compiled from the message settings above (services/automations/flows.compile_legacy).
    flow_version: Mapped[int | None] = mapped_column(Integer)
    activated_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    paused_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    last_run_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_by_user_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("users.id", ondelete="SET NULL")
    )

    __table_args__ = (
        Index(
            "ix_automations_runtime",
            "social_account_id",
            "trigger",
            "status",
            "priority",
            "created_at",
        ),
        CheckConstraint(_in("status", AutomationStatus), name="status"),
        CheckConstraint(f"trigger IS NULL OR {_in('trigger', Trigger)}", name="trigger"),
        CheckConstraint(_in("match_mode", MatchMode), name="match_mode"),
        CheckConstraint(f"action IS NULL OR {_in('action', AutomationAction)}", name="action"),
        CheckConstraint(_in("surge_order", SurgeOrder), name="surge_order"),
        CheckConstraint(_in("post_scope", PostScope), name="post_scope"),
        CheckConstraint(_in("comment_surface", CommentSurface), name="comment_surface"),
        CheckConstraint(
            f"hours_condition IS NULL OR {_in('hours_condition', HoursCondition)}",
            name="hours_condition",
        ),
        CheckConstraint("char_length(name) BETWEEN 1 AND 80", name="name_length"),
        CheckConstraint("cooldown_hours BETWEEN 0 AND 72", name="cooldown_hours"),
        CheckConstraint("cardinality(public_reply_texts) <= 5", name="public_reply_texts"),
        CheckConstraint("cardinality(story_ids) <= 20", name="story_ids"),
        CheckConstraint("cardinality(ad_ids) <= 20", name="ad_ids"),
        CheckConstraint("jsonb_array_length(message_buttons) <= 3", name="message_buttons"),
        CheckConstraint(
            "ai_instructions IS NULL OR char_length(ai_instructions) <= 2000",
            name="ai_instructions_length",
        ),
        CheckConstraint(
            "opening_button IS NULL OR char_length(opening_button) <= 20",
            name="opening_button_length",
        ),
        CheckConstraint(
            "follow_nudge_text IS NULL OR char_length(follow_nudge_text) <= 300",
            name="follow_nudge_text_length",
        ),
        # T4.1 done-when: an incomplete automation cannot be stored as active.
        CheckConstraint(
            "status <> 'active' OR (social_account_id IS NOT NULL AND trigger IS NOT NULL"
            " AND action IS NOT NULL)",
            name="complete_when_active",
        ),
    )


class AutomationFlow(IdMixin, TimestampMixin, TenantScoped, Base):
    """A saved version of an automation's flow (GR-03; schemas/flows.FlowDefinition as JSON). A
    save changes the current version in place until a run has started on it; then it makes the
    next version, so a run always follows the flow it started with."""

    __tablename__ = "automation_flows"

    automation_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("automations.id", ondelete="CASCADE")
    )
    version: Mapped[int] = mapped_column(Integer)
    definition: Mapped[dict[str, Any]] = mapped_column(JSONB)
    created_by_user_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("users.id", ondelete="SET NULL")
    )

    __table_args__ = (
        UniqueConstraint("automation_id", "version"),
        CheckConstraint("version >= 1", name="version"),
    )


class AutomationKeyword(IdMixin, TimestampMixin, TenantScoped, Base):
    __tablename__ = "automation_keywords"

    automation_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("automations.id", ondelete="CASCADE")
    )
    keyword: Mapped[str] = mapped_column(Text)  # as typed
    keyword_normalized: Mapped[str] = mapped_column(Text)  # NFKC, casefold, collapsed spaces

    __table_args__ = (
        UniqueConstraint("automation_id", "keyword_normalized"),
        CheckConstraint("char_length(keyword) BETWEEN 1 AND 100", name="keyword_length"),
    )


class AutomationPost(IdMixin, TimestampMixin, TenantScoped, Base):
    __tablename__ = "automation_posts"

    automation_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("automations.id", ondelete="CASCADE")
    )
    media_item_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("media_items.id", ondelete="CASCADE")
    )
    # media_item_id is filled when the scheduled post publishes (FR-AUT-18). Deleting the
    # scheduled post deletes the link, so a published post's delete clears scheduled_post_id on
    # links that already have their media item first (C-043).
    scheduled_post_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("scheduled_posts.id", ondelete="CASCADE")
    )

    __table_args__ = (
        Index(
            "uq_automation_posts_media_item",
            "automation_id",
            "media_item_id",
            unique=True,
            postgresql_where=sql("media_item_id IS NOT NULL"),
        ),
        Index(
            "uq_automation_posts_scheduled_post",
            "automation_id",
            "scheduled_post_id",
            unique=True,
            postgresql_where=sql("scheduled_post_id IS NOT NULL"),
        ),
        # A scheduled post's automations: the composer, publishing (link_scheduled_post) and the
        # cascade when the post is deleted.
        Index(
            "ix_automation_posts_scheduled_post_id",
            "scheduled_post_id",
            postgresql_where=sql("scheduled_post_id IS NOT NULL"),
        ),
        CheckConstraint(
            "media_item_id IS NOT NULL OR scheduled_post_id IS NOT NULL", name="has_target"
        ),
    )


class Comment(IdMixin, TimestampMixin, TenantScoped, Base):
    __tablename__ = "comments"

    social_account_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("social_accounts.id", ondelete="CASCADE")
    )
    media_item_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("media_items.id", ondelete="CASCADE")
    )
    contact_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("contacts.id", ondelete="SET NULL")
    )
    platform_comment_id: Mapped[str] = mapped_column(Text)
    parent_platform_comment_id: Mapped[str | None] = mapped_column(Text)
    author_platform_user_id: Mapped[str | None] = mapped_column(Text)
    author_username: Mapped[str | None] = mapped_column(Text)
    text: Mapped[str] = mapped_column(Text)
    like_count: Mapped[int] = mapped_column(Integer, server_default=sql("0"))
    hidden: Mapped[bool] = mapped_column(Boolean, server_default=sql("false"))
    deleted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    # A YouTube comment read again by services/youtube_retention.py (C-247); None: only once.
    platform_read_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    commented_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    # A comment on a live broadcast (GR-01); answered by automations on the Live scope (GR-10).
    is_live: Mapped[bool] = mapped_column(Boolean, server_default=sql("false"))
    analysis_status: Mapped[str] = mapped_column(Text, server_default=sql("'pending'"))
    our_reply_platform_id: Mapped[str | None] = mapped_column(Text)
    our_reply_text: Mapped[str | None] = mapped_column(Text)
    our_replied_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    private_reply_message_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("messages.id", ondelete="SET NULL")
    )

    __table_args__ = (
        UniqueConstraint("social_account_id", "platform_comment_id"),
        Index("ix_comments_media_commented", "media_item_id", sql("commented_at DESC")),
        # Comments in a date range: sentiment for a range (TR-AGT-05) and Home (FR-HOME-01).
        Index("ix_comments_workspace_commented", "workspace_id", sql("commented_at DESC")),
        Index(
            "ix_comments_pending_analysis",
            "social_account_id",
            "created_at",
            postgresql_where=sql("analysis_status = 'pending'"),
        ),
        CheckConstraint(_in("analysis_status", AnalysisStatus), name="analysis_status"),
    )


class AutomationRun(IdMixin, TimestampMixin, TenantScoped, Base):
    __tablename__ = "automation_runs"

    automation_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("automations.id", ondelete="CASCADE")
    )
    contact_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("contacts.id", ondelete="SET NULL")
    )
    conversation_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("conversations.id", ondelete="SET NULL")
    )
    trigger_message_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("messages.id", ondelete="CASCADE")
    )
    trigger_comment_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("comments.id", ondelete="CASCADE")
    )
    matched_keyword: Mapped[str] = mapped_column(Text)  # "" for any-comment triggers
    result: Mapped[str] = mapped_column(Text)
    private_reply_message_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("messages.id", ondelete="SET NULL")
    )
    public_reply_platform_id: Mapped[str | None] = mapped_column(Text)
    public_reply_variant: Mapped[int | None] = mapped_column(SmallInteger)
    contact_replied_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    # Tap first (FR-AUT-21): when their tap or reply released the message.
    confirmed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    # Follow nudge (FR-AUT-22): whether they followed the account when the message went out
    # (None: not checked or unknown), and the nudge message if one was sent.
    follows_business: Mapped[bool | None] = mapped_column(Boolean)
    nudge_message_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("messages.id", ondelete="SET NULL")
    )
    error_code: Mapped[str | None] = mapped_column(Text)
    error_message: Mapped[str | None] = mapped_column(Text)
    # GR-03: the automation_flows version a flow run follows (None: the automation runs on its
    # message settings), the step it's at and what it waits for.
    flow_version: Mapped[int | None] = mapped_column(Integer)
    step_id: Mapped[str | None] = mapped_column(Text)
    flow_state: Mapped[str | None] = mapped_column(Text)
    wait_until: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))

    __table_args__ = (
        Index(
            "uq_automation_runs_message",
            "automation_id",
            "trigger_message_id",
            unique=True,
            postgresql_where=sql("trigger_message_id IS NOT NULL"),
        ),
        Index(
            "uq_automation_runs_comment",
            "automation_id",
            "trigger_comment_id",
            unique=True,
            postgresql_where=sql("trigger_comment_id IS NOT NULL"),
        ),
        Index("ix_automation_runs_cooldown", "automation_id", "contact_id", sql("created_at DESC")),
        Index("ix_automation_runs_recent", "automation_id", sql("created_at DESC")),
        Index(
            "ix_automation_runs_queued",
            "automation_id",
            "created_at",
            postgresql_where=sql("result = 'queued'"),
        ),
        Index(
            "ix_automation_runs_awaiting",
            "contact_id",
            "created_at",
            postgresql_where=sql("result = 'awaiting_reply'"),
        ),
        Index(
            "ix_automation_runs_flow_replying",
            "contact_id",
            sql("created_at DESC"),
            postgresql_where=sql("flow_state = 'replying'"),
        ),
        CheckConstraint(_in("result", RunResult), name="result"),
        CheckConstraint(
            "(trigger_message_id IS NULL) <> (trigger_comment_id IS NULL)", name="one_trigger"
        ),
        CheckConstraint(f"flow_state IS NULL OR {_in('flow_state', FlowState)}", name="flow_state"),
    )


class AutomationRunStep(IdMixin, TimestampMixin, TenantScoped, Base):
    """A flow run's step log (GR-03): one row per step it reached, for the Activity page and
    flow analytics. ``detail`` says what happened: the answer, the rule or path taken, the
    tries, or why it failed."""

    __tablename__ = "automation_run_steps"

    run_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("automation_runs.id", ondelete="CASCADE"))
    step_id: Mapped[str] = mapped_column(Text)
    kind: Mapped[str] = mapped_column(Text)  # the step's type
    status: Mapped[str] = mapped_column(Text)
    message_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("messages.id", ondelete="SET NULL")
    )
    detail: Mapped[dict[str, Any]] = mapped_column(JSONB, server_default=sql("'{}'::jsonb"))

    __table_args__ = (
        UniqueConstraint("run_id", "step_id"),
        CheckConstraint(_in("status", StepStatus), name="status"),
    )


class StoryMention(IdMixin, TimestampMixin, TenantScoped, Base):
    """Someone mentioned the account in their story (GR-07): who, when, and the story's media
    link while it is live. The link is Instagram's CDN address, which expires with the story
    (``media_expires_at``); it is never downloaded or copied, and is cleared once it has expired
    (jobs purge_expired). One row per mention message."""

    __tablename__ = "story_mentions"

    social_account_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("social_accounts.id", ondelete="CASCADE")
    )
    contact_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("contacts.id", ondelete="CASCADE"))
    message_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("messages.id", ondelete="CASCADE"))
    mentioned_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    media_url: Mapped[str | None] = mapped_column(Text)
    media_expires_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))

    __table_args__ = (
        UniqueConstraint("message_id"),
        Index("ix_story_mentions_listing", "workspace_id", sql("mentioned_at DESC"), "id"),
        Index("ix_story_mentions_account", "social_account_id", sql("mentioned_at DESC")),
        Index("ix_story_mentions_contact_id", "contact_id"),
        Index(
            "ix_story_mentions_expiring",
            "media_expires_at",
            postgresql_where=sql("media_url IS NOT NULL"),
        ),
    )


class EntryLink(IdMixin, TimestampMixin, TenantScoped, Base):
    """An entry link (GR-08): ``ig.me/m/<username>?ref=<code>`` opens a DM with the account and
    Instagram sends the code back as a referral. ``automation_id`` is the entry link automation
    that starts when someone opens the DM from it (null once that automation is deleted, so the
    link's counts stay). The code is unique per account and never changes."""

    __tablename__ = "entry_links"

    social_account_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("social_accounts.id", ondelete="CASCADE")
    )
    automation_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("automations.id", ondelete="SET NULL")
    )
    code: Mapped[str] = mapped_column(Text)
    name: Mapped[str] = mapped_column(Text)

    __table_args__ = (
        UniqueConstraint("social_account_id", "code"),
        Index("ix_entry_links_listing", "workspace_id", sql("created_at DESC"), "id"),
        Index(
            "ix_entry_links_automation_id",
            "automation_id",
            postgresql_where=sql("automation_id IS NOT NULL"),
        ),
        CheckConstraint("char_length(name) BETWEEN 1 AND 80", name="name_length"),
        CheckConstraint("code ~ '^[A-Za-z0-9_-]{3,40}$'", name="code_format"),
    )


class IceBreaker(IdMixin, TimestampMixin, TenantScoped, Base):
    """A conversation starter of an Instagram account (GR-11): up to 4 questions shown in a new
    chat. A tap comes back as a postback whose payload is ``ib:{id}`` (the id never changes while
    the position keeps its row, so starters already shown in people's apps keep working). It starts
    ``automation_id`` (an automation on the ``ice_breaker`` trigger) or, with ``answer_with_ai``,
    leaves the tap to the inbox AI. ``synced_at`` and ``sync_error`` say how the last push to
    Instagram went (the same on every row of the account)."""

    __tablename__ = "ice_breakers"

    social_account_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("social_accounts.id", ondelete="CASCADE")
    )
    position: Mapped[int] = mapped_column(SmallInteger)
    question: Mapped[str] = mapped_column(Text)
    automation_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("automations.id", ondelete="SET NULL")
    )
    answer_with_ai: Mapped[bool] = mapped_column(Boolean, server_default=sql("false"))
    synced_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    sync_error: Mapped[str | None] = mapped_column(Text)

    __table_args__ = (
        UniqueConstraint("social_account_id", "position"),
        Index("ix_ice_breakers_automation_id", "automation_id"),
        CheckConstraint("position BETWEEN 0 AND 3", name="position"),
        CheckConstraint("char_length(question) BETWEEN 1 AND 80", name="question_length"),
        CheckConstraint("automation_id IS NULL OR NOT answer_with_ai", name="one_target"),
    )


class TrackedLink(IdMixin, TimestampMixin, TenantScoped, Base):
    """A link button sent through our redirect (GR-15): ``/l/<code>`` answers 302 to ``url``.

    The code is an opaque random token (services/automations/links.py) mapped here, so the run,
    step and contact are never in the URL. One row per run, step and button: a retried send finds
    its link instead of making another. ``url`` is the author's https address, checked again when
    the link is followed."""

    __tablename__ = "tracked_links"

    automation_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("automations.id", ondelete="CASCADE")
    )
    run_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("automation_runs.id", ondelete="CASCADE"))
    contact_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("contacts.id", ondelete="CASCADE"))
    step_id: Mapped[str] = mapped_column(Text)
    button_index: Mapped[int] = mapped_column(SmallInteger)
    code: Mapped[str] = mapped_column(Text)
    title: Mapped[str] = mapped_column(Text)
    url: Mapped[str] = mapped_column(Text)

    __table_args__ = (
        UniqueConstraint("code"),
        UniqueConstraint("run_id", "step_id", "button_index"),
        Index("ix_tracked_links_automation_id", "automation_id"),
        CheckConstraint("char_length(code) BETWEEN 16 AND 64", name="code_length"),
    )


class LinkClick(IdMixin, CreatedAtMixin, TenantScoped, Base):
    """One counted click on a tracked link (GR-15). ``created_at`` is the click. Link previews
    and bots are not stored (links.is_bot). The automation and step are copied from the link so
    the funnel reads this table alone."""

    __tablename__ = "link_clicks"

    link_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("tracked_links.id", ondelete="CASCADE"))
    automation_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("automations.id", ondelete="CASCADE")
    )
    run_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("automation_runs.id", ondelete="CASCADE"))
    contact_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("contacts.id", ondelete="CASCADE"))
    step_id: Mapped[str] = mapped_column(Text)

    __table_args__ = (
        Index("ix_link_clicks_automation_id_created_at", "automation_id", "created_at"),
    )
