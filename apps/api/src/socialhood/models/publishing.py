"""Publishing (§5.7; FR-PUB-01…14, F-13): scheduled posts with their media and target accounts,
weekly posting times (FR-PUB-09) and saved hashtag groups (FR-PUB-12).

The P7 contract. The limits below are shared: the composer's checklist (FR-PUB-10), the
scheduling rules (T7.1), the publish jobs (T7.3) and the database checks all read them.

Lifecycle (F-13): a post starts as a ``draft``; its accounts are its target rows, ``pending``
while the post is a draft or scheduled. Schedule, queue and publish now make it ``scheduled``;
the dispatcher claims each pending target of a due post (target ``publishing``, post
``publishing``), publish_target creates the containers (``container_created``) and poll_container
publishes them (``published``) or gives up (``failed``). The post's status then derives from its
targets: all published → ``published``, some → ``partially_published``, none → ``failed``.
``canceled`` targets will never run (for example, the account was disconnected before the publish
time); a post whose targets are all canceled is ``canceled``.
"""

from __future__ import annotations

import datetime as dt
import uuid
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
    Time,
    UniqueConstraint,
)
from sqlalchemy import text as sql
from sqlalchemy.dialects.postgresql import ARRAY, JSONB
from sqlalchemy.orm import Mapped, mapped_column

from socialhood.db.base import Base, IdMixin, TimestampMixin
from socialhood.db.tenancy import TenantScoped
from socialhood.models.identity import _in

# ---------------------------------------------------------------- limits (FR-PUB-01, FR-PUB-10)

CAPTION_MAX_CHARS = 2200  # Instagram's caption limit; also each per-account override there
# A Facebook Page post's text (63,206 characters, the figure Meta's Pages documentation and Page
# tools give; unverified until a real Page publishes one, C-131). A cross-posted post is held to
# the strictest limit of its accounts (``rules.caption_limit``).
FACEBOOK_CAPTION_MAX_CHARS = 63_206
# What the columns and request bodies hold: the longest any platform takes. The checklist applies
# the platform's own limit.
STORED_CAPTION_MAX_CHARS = max(CAPTION_MAX_CHARS, FACEBOOK_CAPTION_MAX_CHARS)
MAX_HASHTAGS = 30  # per caption, hashtag groups included (FR-PUB-12)
MAX_MENTIONS = 20
FIRST_COMMENT_MAX_CHARS = 2200  # FR-PUB-11
CAROUSEL_MIN_ASSETS = 2
CAROUSEL_MAX_ASSETS = 10
MAX_ASSETS = CAROUSEL_MAX_ASSETS
# Schedule, reschedule and calendar moves refuse a time closer than this (F-13, FR-PUB-08; owner
# 2026-11-08: 1 minute, was 5). AI apps over MCP get the same rule (owner 2026-11-11).
MIN_SCHEDULE_LEAD = dt.timedelta(minutes=1)
# A posting time is free when no scheduled or publishing target of the account is this close
# to it (FR-PUB-09).
SLOT_BUSY_WITHIN = dt.timedelta(minutes=30)
HASHTAG_GROUP_NAME_MAX_CHARS = 40
REVIEW_NOTE_MAX_CHARS = 500  # GR-48: the note sent back with a post
SUGGESTED_HASHTAGS_MAX = 20  # FR-PUB-02
CALENDAR_MAX_DAYS = 42  # six weeks: a month grid (§2.15 …/calendar)
# Instagram's rolling 24 h limit on API-published posts (a carousel counts once). Meta's pages
# disagree (read 2026-11-01): the Content Publishing guide says 100 in its limitations and 50 in
# its carousel section (developers.facebook.com/docs/instagram-platform/content-publishing/); the
# IG User media_publish and content_publishing_limit references say 50
# (developers.facebook.com/documentation/instagram-platform/instagram-graph-api/reference/ig-user/
# media_publish.md and content_publishing_limit.md). So we plan with the lower number: this is the
# checklist's limit for the composer and MCP alike, and the fallback when the quota can't be read.
# At publish time the account's live content_publishing_limit (quota_total) decides.
DEFAULT_PUBLISHING_LIMIT = 50
# Instagram Stories (GR-39, C-114; limits from Meta's Content Publishing guide, unverified until a
# real account publishes one): a story is one image or one video, live for 24 hours, with no
# caption. Story videos run 3 to 60 seconds; 9:16 is the shape Meta recommends.
STORY_LIFETIME = dt.timedelta(hours=24)
STORY_VIDEO_MIN_S = 3
STORY_VIDEO_MAX_S = 60
# Facebook Reels (C-131; Meta's Reels publishing limits, unverified until a real Page publishes
# one): a Reel is one video of 3 to 90 seconds; 9:16 is the shape Meta recommends.
FACEBOOK_REEL_MIN_S = 3
FACEBOOK_REEL_MAX_S = 90

# YouTube (C-196; YouTube Data API videos resource, checked 2026-11-14): a title of 1 to 100
# characters, a description (the caption) of up to 5,000 bytes, tags of 500 characters in all,
# none of them with "<" or ">". A Short is a vertical video of up to 3 minutes (YouTube's help
# page "Upload YouTube Shorts", 2026-11-14: Shorts can be up to 3 minutes long).
YOUTUBE_TITLE_MAX_CHARS = 100
YOUTUBE_DESCRIPTION_MAX_BYTES = 5000
YOUTUBE_TAGS_MAX_CHARS = 500
YOUTUBE_SHORT_MAX_S = 180
# C-203: a custom thumbnail (thumbnails.set): YouTube takes JPG, PNG, GIF or BMP up to 2 MB; our
# image uploads are JPG, PNG, WEBP or HEIC, so JPG and PNG are what both take.
YOUTUBE_THUMBNAIL_MAX_BYTES = 2 * 1024 * 1024
YOUTUBE_THUMBNAIL_FORMATS = frozenset({"jpg", "jpeg", "png"})

# Instagram extras (FR-PUB-07, C-134; Meta's IG User Media and IG Media Collaborators references,
# checked 2026-10-25). The publishing reference allows up to 3 collaborators and the
# collaborators reference says up to 5: we allow 3. Meta states no limit on user tags; 20 per
# image is Instagram's own limit in the app (unverified for the API).
COLLABORATORS_MAX = 3
USER_TAGS_MAX_PER_IMAGE = 20
USER_TAGS_MAX = 200  # a request's total across a carousel
INSTAGRAM_USERNAME_MAX_CHARS = 30
# A Reel (single Instagram video): 3 seconds to 15 minutes, up to 300 MB (Meta's IG User Media
# reference). Our upload cap is lower, ``post_video_max_mb`` (C-134).
IG_REEL_MIN_S = 3
IG_REEL_MAX_S = 900
IG_REEL_MAX_BYTES = 300 * 1024 * 1024
REEL_COVER_MAX_BYTES = 8 * 1024 * 1024  # a cover image: JPEG, up to 8 MB, sRGB
REEL_AUDIO_NAME_MAX_CHARS = 100  # Meta states no limit; kept short (unverified)
# After a post with collaborators publishes, their invite status is read every
# COLLABORATOR_CHECK_EVERY for COLLABORATOR_CHECK_FOR (and on demand).
COLLABORATOR_CHECK_EVERY = dt.timedelta(hours=1)
COLLABORATOR_CHECK_FOR = dt.timedelta(days=3)

# ---------------------------------------------------------------- publish job timing (T7.3)

PUBLISH_ATTEMPTS = 3  # FR-PUB-05: transient failures are retried up to 3 times
# poll_container: every 60 s for polls 1 to 5, then every 5 minutes for polls 6 to 10 (Meta asks
# for at most one status call per minute); still IN_PROGRESS after poll 10 (30 minutes): failed.
POLL_FAST_COUNT = 5
POLL_FAST_DELAY = dt.timedelta(seconds=60)
POLL_SLOW_DELAY = dt.timedelta(minutes=5)
POLL_MAX = 10
PROCESSING_TIMEOUT_SUFFIX = " took too long to process the video"
PROCESSING_TIMEOUT_MESSAGE = "Instagram" + PROCESSING_TIMEOUT_SUFFIX


class ScheduledPostStatus(StrEnum):
    DRAFT = "draft"
    SCHEDULED = "scheduled"
    PUBLISHING = "publishing"
    PUBLISHED = "published"
    PARTIALLY_PUBLISHED = "partially_published"
    FAILED = "failed"
    CANCELED = "canceled"
    # GR-48: an agent's post in a workspace that asks for approval; it keeps its time and format
    # and the dispatcher never claims it (only scheduled and publishing posts are due).
    PENDING_APPROVAL = "pending_approval"


class PostFormat(StrEnum):
    """Derived from the assets on every save (§5.7 format rules)."""

    IMAGE = "image"  # exactly 1 image
    CAROUSEL = "carousel"  # 2 to 10 images and videos
    REEL = "reel"  # exactly 1 video (Instagram publishes single videos as Reels)
    STORY = "story"  # exactly 1 image or video, chosen as a Story (GR-39); no caption
    TEXT = "text"  # no media, a caption: a text or link post on Facebook Pages only (GR-30)


class PostKind(StrEnum):
    """What the owner chose in the composer (GR-39). Stored, not derived: a Story draft with the
    wrong media has no format yet, and must still be checked as a Story. ``reel`` (C-131) is the
    choice to publish a Page's single video as a Facebook Reel instead of a normal video;
    Instagram already publishes every single video as a Reel."""

    POST = "post"
    STORY = "story"
    REEL = "reel"


class TargetStatus(StrEnum):
    PENDING = "pending"  # a draft's or scheduled post's account, not claimed yet
    PUBLISHING = "publishing"  # claimed by the dispatcher; publish_target is creating containers
    CONTAINER_CREATED = "container_created"  # poll_container is waiting for Instagram
    PUBLISHED = "published"
    FAILED = "failed"
    CANCELED = "canceled"


class ScheduledPost(IdMixin, TimestampMixin, TenantScoped, Base):
    __tablename__ = "scheduled_posts"

    status: Mapped[str] = mapped_column(Text, server_default=sql("'draft'"))
    format: Mapped[str | None] = mapped_column(Text)
    kind: Mapped[str] = mapped_column(Text, server_default=sql("'post'"))
    caption: Mapped[str] = mapped_column(Text, server_default=sql("''"))
    first_comment: Mapped[str | None] = mapped_column(Text)
    # FR-PUB-07 (C-134), Instagram only: collaborator usernames (without "@"), the Facebook Page
    # id of the location, and a Reel's options: a cover image (an uploaded asset) or a frame of
    # the video, whether it also shows in the feed, and an audio name.
    collaborators: Mapped[list[str]] = mapped_column(ARRAY(Text), server_default=sql("'{}'"))
    location_id: Mapped[str | None] = mapped_column(Text)
    cover_asset_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("media_assets.id", ondelete="SET NULL")
    )
    cover_offset_ms: Mapped[int | None] = mapped_column(Integer)
    share_to_feed: Mapped[bool] = mapped_column(Boolean, server_default=sql("true"))
    audio_name: Mapped[str | None] = mapped_column(Text)
    # A draft may hold the time it was started at (a calendar click); a scheduled post always has
    # one (the ``schedulable`` check).
    publish_at: Mapped[dt.datetime | None] = mapped_column(DateTime(timezone=True))
    published_at: Mapped[dt.datetime | None] = mapped_column(DateTime(timezone=True))
    # When the post last counted against scheduled_posts_monthly: a post counts once per billing
    # period, so unscheduling and scheduling again in the same period costs nothing (C-043).
    counted_at: Mapped[dt.datetime | None] = mapped_column(DateTime(timezone=True))
    created_by_user_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("users.id", ondelete="SET NULL")
    )
    # GR-48: the last approval or send-back, and the note sent back with it (shown on the draft
    # until it is sent for approval again).
    review_note: Mapped[str | None] = mapped_column(Text)
    reviewed_at: Mapped[dt.datetime | None] = mapped_column(DateTime(timezone=True))
    reviewed_by_user_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("users.id", ondelete="SET NULL")
    )

    __table_args__ = (
        # The calendar and list range queries (…/calendar, FR-PUB-08).
        Index("ix_scheduled_posts_workspace_publish_at", "workspace_id", "publish_at"),
        # The publish dispatcher: due posts across workspaces (TR-JOB-03).
        Index(
            "ix_scheduled_posts_due",
            "publish_at",
            postgresql_where=sql("status IN ('scheduled', 'publishing')"),
        ),
        CheckConstraint(_in("status", ScheduledPostStatus), name="status"),
        CheckConstraint(f"format IS NULL OR {_in('format', PostFormat)}", name="format"),
        CheckConstraint(_in("kind", PostKind), name="kind"),
        CheckConstraint(f"cardinality(collaborators) <= {COLLABORATORS_MAX}", name="collaborators"),
        CheckConstraint("cover_offset_ms IS NULL OR cover_offset_ms >= 0", name="cover_offset"),
        CheckConstraint(
            "audio_name IS NULL OR char_length(audio_name) BETWEEN 1 AND "
            f"{REEL_AUDIO_NAME_MAX_CHARS}",
            name="audio_name_length",
        ),
        CheckConstraint(
            "review_note IS NULL OR char_length(review_note) BETWEEN 1 AND "
            f"{REVIEW_NOTE_MAX_CHARS}",
            name="review_note_length",
        ),
        # A story format only comes from a Story choice (GR-39).
        CheckConstraint("format IS DISTINCT FROM 'story' OR kind = 'story'", name="story_kind"),
        CheckConstraint(
            f"char_length(caption) <= {STORED_CAPTION_MAX_CHARS}", name="caption_length"
        ),
        CheckConstraint(
            "first_comment IS NULL OR char_length(first_comment) BETWEEN 1 AND "
            f"{FIRST_COMMENT_MAX_CHARS}",
            name="first_comment_length",
        ),
        # Everything past draft has a time and a valid set of media.
        CheckConstraint(
            "status = 'draft' OR (publish_at IS NOT NULL AND format IS NOT NULL)",
            name="schedulable",
        ),
    )


class ScheduledPostAsset(IdMixin, TimestampMixin, TenantScoped, Base):
    """One image or video of a post, in order. Replaced as a whole on every save."""

    __tablename__ = "scheduled_post_assets"

    scheduled_post_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("scheduled_posts.id", ondelete="CASCADE")
    )
    # RESTRICT: an asset in a post can't be deleted from the library.
    media_asset_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("media_assets.id", ondelete="RESTRICT"), index=True
    )
    position: Mapped[int] = mapped_column(SmallInteger)  # 0-based
    # FR-PUB-07: Instagram user tags on an image, [{username, x, y}] with x and y between 0 and 1
    # (fractions of the width and height from the top left).
    user_tags: Mapped[list[dict[str, Any]]] = mapped_column(JSONB, server_default=sql("'[]'"))

    __table_args__ = (
        UniqueConstraint("scheduled_post_id", "position"),
        CheckConstraint(f"position BETWEEN 0 AND {MAX_ASSETS - 1}", name="position"),
    )


class ScheduledPostTarget(IdMixin, TimestampMixin, TenantScoped, Base):
    """One account a post publishes to, and how that went."""

    __tablename__ = "scheduled_post_targets"

    scheduled_post_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("scheduled_posts.id", ondelete="CASCADE")
    )
    social_account_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("social_accounts.id", ondelete="CASCADE")
    )
    caption_override: Mapped[str | None] = mapped_column(Text)
    status: Mapped[str] = mapped_column(Text, server_default=sql("'pending'"))
    claimed_at: Mapped[dt.datetime | None] = mapped_column(DateTime(timezone=True))
    attempts: Mapped[int] = mapped_column(SmallInteger, server_default=sql("0"))
    poll_count: Mapped[int] = mapped_column(SmallInteger, server_default=sql("0"))
    container_id: Mapped[str | None] = mapped_column(Text)  # the parent container
    child_container_ids: Mapped[list[str]] = mapped_column(
        ARRAY(Text), server_default=sql("'{}'")
    )  # carousel children in order
    platform_media_id: Mapped[str | None] = mapped_column(Text)
    permalink: Mapped[str | None] = mapped_column(Text)
    published_at: Mapped[dt.datetime | None] = mapped_column(DateTime(timezone=True))
    error_code: Mapped[str | None] = mapped_column(Text)
    error_message: Mapped[str | None] = mapped_column(Text)
    # FR-PUB-11: set once post_first_comment has run; neither set while it is pending.
    first_comment_platform_id: Mapped[str | None] = mapped_column(Text)
    first_comment_error: Mapped[str | None] = mapped_column(Text)
    # FR-PUB-07: each collaborator's invite after publishing, [{username, status}] with status
    # pending or accepted, and when it was last read from Instagram.
    collaborator_statuses: Mapped[list[dict[str, Any]]] = mapped_column(
        JSONB, server_default=sql("'[]'")
    )
    collaborators_checked_at: Mapped[dt.datetime | None] = mapped_column(DateTime(timezone=True))
    # C-195/C-196: per-target choices a platform needs beyond the caption (YouTube's title,
    # privacy and the like: schemas/publishing.YouTubeOptions); None for every other platform.
    options: Mapped[dict[str, Any] | None] = mapped_column(JSONB)
    # C-196, a direct YouTube upload: when the opened session runs out (None once the video is
    # there, or never opened). ``container_id`` holds the session's address meanwhile, and
    # ``platform_media_id`` the video id once the upload finished.
    upload_expires_at: Mapped[dt.datetime | None] = mapped_column(DateTime(timezone=True))
    # C-196: what YouTube was last sent for the target's video (title, description, privacy,
    # publish time...), so an edit calls videos.update only when something there changed.
    sent_metadata: Mapped[dict[str, Any] | None] = mapped_column(JSONB)

    __table_args__ = (
        UniqueConstraint("scheduled_post_id", "social_account_id"),
        # The dispatcher's join from due posts to their unclaimed targets.
        Index(
            "ix_scheduled_post_targets_pending",
            "scheduled_post_id",
            postgresql_where=sql("status = 'pending'"),
        ),
        # An account's targets: free posting times (FR-PUB-09), posts published in the last 24 h
        # against the publishing limit (FR-PUB-10, UX-SCR-04).
        Index("ix_scheduled_post_targets_account_status", "social_account_id", "status"),
        # The expiry job: direct YouTube uploads opened and never finished (C-196).
        Index(
            "ix_scheduled_post_targets_upload_expires_at",
            "upload_expires_at",
            postgresql_where=sql("upload_expires_at IS NOT NULL"),
        ),
        CheckConstraint(_in("status", TargetStatus), name="status"),
        CheckConstraint(
            "caption_override IS NULL OR "
            f"char_length(caption_override) <= {STORED_CAPTION_MAX_CHARS}",
            name="caption_override_length",
        ),
        CheckConstraint("attempts >= 0 AND poll_count >= 0", name="counters"),
        CheckConstraint(
            f"cardinality(child_container_ids) <= {CAROUSEL_MAX_ASSETS}", name="children"
        ),
        CheckConstraint(
            "status <> 'published' OR platform_media_id IS NOT NULL", name="published_media"
        ),
    )


class PostingSlot(IdMixin, TimestampMixin, TenantScoped, Base):
    """A weekly posting time of an account (FR-PUB-09), in the workspace time zone. Replaced as a
    whole by PUT …/posting-slots; changing them never moves posts already scheduled."""

    __tablename__ = "posting_slots"

    social_account_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("social_accounts.id", ondelete="CASCADE")
    )
    weekday: Mapped[int] = mapped_column(SmallInteger)  # 0 = Monday … 6 = Sunday
    local_time: Mapped[dt.time] = mapped_column(Time)  # whole minutes

    __table_args__ = (
        UniqueConstraint("social_account_id", "weekday", "local_time"),
        CheckConstraint("weekday BETWEEN 0 AND 6", name="weekday"),
        CheckConstraint("date_trunc('minute', local_time) = local_time", name="whole_minute"),
    )


class HashtagGroup(IdMixin, TimestampMixin, TenantScoped, Base):
    """A named set of hashtags (FR-PUB-12), inserted into a caption or first comment with a
    click. Stored without "#", lowercase."""

    __tablename__ = "hashtag_groups"

    name: Mapped[str] = mapped_column(Text)
    hashtags: Mapped[list[str]] = mapped_column(ARRAY(Text))

    __table_args__ = (
        Index(
            "uq_hashtag_groups_workspace_id_lower_name",
            "workspace_id",
            sql("lower(name)"),
            unique=True,
        ),
        CheckConstraint(
            f"char_length(name) BETWEEN 1 AND {HASHTAG_GROUP_NAME_MAX_CHARS}", name="name_length"
        ),
        CheckConstraint(
            f"cardinality(hashtags) BETWEEN 1 AND {MAX_HASHTAGS}", name="hashtags_count"
        ),
        CheckConstraint(
            "array_to_string(hashtags, ' ') = lower(array_to_string(hashtags, ' '))"
            " AND strpos(array_to_string(hashtags, ' '), '#') = 0",
            name="hashtags_normalized",
        ),
    )
