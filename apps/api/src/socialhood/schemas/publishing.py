"""Publishing shapes (§2.15 …/scheduled-posts, …/calendar, …/posting-slots, …/hashtag-groups,
…/media-assets, …/ai/caption and …/ai/hashtags; §5.10 ScheduledPost; FR-PUB-01…14, F-13,
UX-SCR-04, UX-SCR-13, UX-SCR-14).

The P7 contract. ``scheduled_post.updated`` carries a ``ScheduledPost`` (TR-RT-03), so the composer
and the Schedule page patch their caches from events.

Conventions:
- Times are UTC instants. Posting times (``local_time``) and calendar dates are in the workspace
  time zone, which every calendar and posting-times answer states.
- One set of field names serves the draft body, 422 validation errors (FieldError) and checklist
  items, so the composer can mark the control to fix: ``targets``, ``targets.{i}``,
  ``targets.{i}.caption_override``, ``asset_ids``, ``asset_ids.{i}``, ``caption``,
  ``first_comment``, ``publish_at`` (``{i}`` is the index in the body's list).
- A post can be edited (PUT), unscheduled or moved while it is a draft or scheduled; once a
  target is claimed it is ``publishing`` and those answer 409 conflict ("Publishing started").
  PUT also takes a failed or canceled post, which becomes a draft again (Edit and retry,
  UX-SCR-13). Delete works in any status but publishing.
"""

from __future__ import annotations

import uuid
from datetime import date, datetime, time
from typing import Annotated, Literal

from pydantic import Field, field_validator

from socialhood.models.publishing import (
    CAPTION_MAX_CHARS,
    COLLABORATORS_MAX,
    FIRST_COMMENT_MAX_CHARS,
    HASHTAG_GROUP_NAME_MAX_CHARS,
    INSTAGRAM_USERNAME_MAX_CHARS,
    MAX_ASSETS,
    MAX_HASHTAGS,
    REEL_AUDIO_NAME_MAX_CHARS,
    REVIEW_NOTE_MAX_CHARS,
    STORED_CAPTION_MAX_CHARS,
    SUGGESTED_HASHTAGS_MAX,
    USER_TAGS_MAX,
    YOUTUBE_TAGS_MAX_CHARS,
    YOUTUBE_TITLE_MAX_CHARS,
)
from socialhood.schemas.automations import StatusName as AutomationStatusName
from socialhood.schemas.automations import TriggerName
from socialhood.schemas.common import RequestModel, ResponseModel
from socialhood.schemas.inbox import ErrorInfo, MediaAssetOut, ScheduledMessage

ScheduledPostStatusName = Literal[
    "draft",
    "scheduled",
    "publishing",
    "published",
    "partially_published",
    "failed",
    "canceled",
    "pending_approval",
]
PostFormatName = Literal["image", "carousel", "reel", "story", "text"]
PostKind = Literal["post", "story", "reel"]
TargetStatusName = Literal[
    "pending", "publishing", "container_created", "published", "failed", "canceled"
]
# The List view's tabs (UX-SCR-04):
# - scheduled: scheduled and publishing, soonest first
# - drafts: drafts, most recently edited first (also the right rail's Unscheduled drafts)
# - published: published and partially_published, newest first
# - failed: failed and canceled, newest first
# - pending: waiting for approval (GR-48), soonest first
ScheduledPostView = Literal["scheduled", "drafts", "published", "failed", "pending"]
BulkActionName = Literal["shift", "unschedule", "delete"]
CalendarLayer = Literal["posts", "messages", "slots"]
FirstCommentStatus = Literal["pending", "posted", "failed"]
CollaboratorInvite = Literal["pending", "accepted"]

# The composer's checklist (FR-PUB-10, UX-SCR-13), in this order:
# - accounts: at least one account; each is connected and can publish (Capability.PUBLISH)
# - media: at least one asset, and the assets make a format (1 image; 1 video, a Reel; 2 to 10
#   images and videos, a carousel; ``kind: story`` makes one image or video a Story)
# - media_files: each asset's type, size, aspect ratio and video length (TR-MED-02)
# - caption: the caption and each per-account caption within the strictest limit of the accounts
#   they go to (2,200 for Instagram, 63,206 for a Facebook Page)
# - hashtags: at most 30 hashtags in each caption
# - mentions: at most 20 @mentions in each caption
# - extras: Instagram collaborators (up to 3, not on Stories or Facebook-only posts), user tags on
#   photos, the location (a Facebook Page id) and a Reel's cover and audio name (FR-PUB-07); only
#   listed when the post uses one
# - youtube: each YouTube channel's options are complete (title, made for kids, AI disclosure:
#   ``targets.{i}.options``), its video is uploaded (direct route) and a Short is vertical and up
#   to 3 minutes; only listed when the post has a YouTube channel (C-196)
# - publishing_limit: room in each account's 24-hour publishing limit on the post's day
# - publish_at: at least 1 minute from now (only when the post has a time)
ChecklistKey = Literal[
    "accounts",
    "media",
    "media_files",
    "caption",
    "hashtags",
    "mentions",
    "extras",
    "youtube",
    "publishing_limit",
    "publish_at",
]
CHECKLIST_KEYS: tuple[ChecklistKey, ...] = (
    "accounts",
    "media",
    "media_files",
    "caption",
    "hashtags",
    "mentions",
    "extras",
    "youtube",
    "publishing_limit",
    "publish_at",
)
# A YouTube target's upload (C-196): ``direct`` when every account of the post is a YouTube
# channel (the file goes from the browser or the AI app straight to YouTube), ``media`` when the
# post also goes to Instagram or Facebook (the file is in the media tray and our publish job sends
# it to YouTube at the time).
YouTubeRoute = Literal["direct", "media"]
YouTubeState = Literal[
    "waiting_for_file", "uploading", "processing", "scheduled", "published", "failed"
]

# As typed: with or without "#", any case; stored without "#", lowercase. Letters, digits and
# underscores only (else a field error on ``hashtags.{i}``).
Hashtag = Annotated[str, Field(min_length=1, max_length=100)]
# An Instagram username as typed, with or without "@" (FR-PUB-07).
HandleIn = Annotated[str, Field(min_length=1, max_length=INSTAGRAM_USERNAME_MAX_CHARS + 1)]


# ---- scheduled posts


def youtube_tags_length(tags: list[str]) -> int:
    """YouTube's count: each tag, plus 2 for the quotes of a tag with a space, plus the commas."""
    return sum(len(t) + (2 if " " in t else 0) for t in tags) + max(0, len(tags) - 1)


class YouTubeOptions(RequestModel):
    """A YouTube channel's choices for its video (C-196), on ``TargetIn.options`` and on the
    post's target. The description is the caption (or the target's ``caption_override``).
    Stored in ``scheduled_post_targets.options``. ``made_for_kids`` and ``synthetic_media`` have
    no default: the person answers both (COPPA; realistic AI-altered content). None is "not
    answered yet" (C-247): it can be saved, but nothing is scheduled or uploaded with it.

    - ``title``: 1 to 100 characters, no ``<`` or ``>`` (YouTube refuses them);
    - ``tags``: at most 500 characters in all, as YouTube counts them (a tag with a space counts
      its quotes, and each comma between tags counts);
    - ``format``: a ``short`` is checked to be vertical and up to 3 minutes (YouTube decides from
      the file's shape and length; there is no separate call);
    - ``thumbnail_media_id`` (C-203): an uploaded JPG or PNG of up to 2 MB, set on YouTube once
      the video is there (services/post_publishing/youtube_thumbnail.py)."""

    title: str = Field(min_length=1, max_length=YOUTUBE_TITLE_MAX_CHARS)
    privacy: Literal["public", "unlisted", "private"] = "public"
    made_for_kids: bool | None
    synthetic_media: bool | None
    category_id: str | None = Field(default=None, max_length=4, pattern=r"^\d{1,4}$")
    tags: list[Annotated[str, Field(min_length=1, max_length=YOUTUBE_TAGS_MAX_CHARS)]] = Field(
        default_factory=list, max_length=100
    )
    notify_subscribers: bool = True
    format: Literal["video", "short"] = "video"
    thumbnail_media_id: uuid.UUID | None = None

    @property
    def answered(self) -> bool:
        return self.made_for_kids is not None and self.synthetic_media is not None

    @field_validator("title")
    @classmethod
    def _title(cls, value: str) -> str:
        value = value.strip()
        if not value:
            raise ValueError("Give the video a title.")
        if "<" in value or ">" in value:
            raise ValueError("A YouTube title can't contain < or >.")
        return value

    @field_validator("tags")
    @classmethod
    def _tags(cls, value: list[str]) -> list[str]:
        tags = list(dict.fromkeys(t.strip() for t in value if t.strip()))
        if any("<" in t or ">" in t for t in tags):
            raise ValueError("A YouTube tag can't contain < or >.")
        if youtube_tags_length(tags) > YOUTUBE_TAGS_MAX_CHARS:
            raise ValueError(f"Keep the tags to {YOUTUBE_TAGS_MAX_CHARS} characters in all.")
        return tags


class YouTubeTargetState(ResponseModel):
    """Where a YouTube target's video is (C-196). ``upload_expires_at``: a direct upload that was
    opened and not finished runs out then (the post goes back to a draft: "The upload didn't
    finish"). ``url``: the video on YouTube once there is one (a Short's /shorts/ link).
    C-203, with a custom thumbnail chosen: its image (``thumbnail_url``), whether YouTube has it
    (``thumbnail_status``: pending until the video is there and it was sent) and, when YouTube
    refused it, why (``thumbnail_error``; the video itself is not affected)."""

    route: YouTubeRoute
    state: YouTubeState
    video_id: str | None = None
    upload_expires_at: datetime | None = None
    url: str | None = None
    thumbnail_url: str | None = None
    thumbnail_status: Literal["pending", "set", "failed"] | None = None
    thumbnail_error: str | None = None


class YouTubeUploadStart(RequestModel):
    """POST …/scheduled-posts/{id}/youtube-upload: open a direct upload for the post's YouTube
    target. ``target_id`` is the target's channel (its ``social_account_id``)."""

    target_id: uuid.UUID
    file_size: int = Field(ge=1, le=256 * 1024**3)  # YouTube's 256 GB
    content_type: str = Field(min_length=1, max_length=100, pattern=r"^video/[\w.+-]+$")
    file_name: str | None = Field(default=None, max_length=255)


class YouTubeUploadSession(ResponseModel):
    """Where the file goes: PUT it to ``upload_url`` in pieces of ``chunk_bytes`` (the last may be
    shorter) with ``Content-Range: bytes {first}-{last}/{total}``. 308 means "go on" (its
    ``Range`` header says what arrived); 200 or 201 means done, with the video's JSON (its
    ``id``). To resume, PUT nothing with ``Content-Range: bytes */{total}``. The address works
    for this one file until ``expires_at``; no token is needed or given."""

    target_id: uuid.UUID
    upload_url: str
    chunk_bytes: int
    expires_at: datetime


class YouTubeUploadComplete(RequestModel):
    """POST …/youtube-upload/complete: the finished upload's video id (from YouTube's answer)."""

    target_id: uuid.UUID
    video_id: str = Field(min_length=1, max_length=64, pattern=r"^[A-Za-z0-9_-]+$")


class UserTag(ResponseModel):
    """An Instagram account tagged on a photo at a point: ``x`` and ``y`` are fractions (0 to 1)
    of the photo's width and height from its top left (FR-PUB-07)."""

    username: str
    x: float
    y: float


class PostAsset(ResponseModel):
    """One image or video of the post (§5.10), in order. ``id`` is the media asset's id: the
    composer sends these ids back, reordered, in ``asset_ids``."""

    id: uuid.UUID
    resource_type: Literal["image", "video"]
    url: str  # the uploaded file (media_assets.secure_url)
    thumbnail_url: str | None = None  # images: the image; videos: a frame of the video
    width: int | None = None
    height: int | None = None
    duration_s: float | None = None
    position: int  # 0-based
    user_tags: list[UserTag] = Field(default_factory=list)  # photos only


class FirstCommentResult(ResponseModel):
    """FR-PUB-11 for one account: the first comment is posted right after the post; a failure
    leaves the post published and is shown on it."""

    status: FirstCommentStatus
    platform_comment_id: str | None = None
    error: str | None = None


class CollaboratorResult(ResponseModel):
    """One collaborator's invite on a published post (FR-PUB-07). A collaborator can't be changed
    after publishing."""

    username: str
    status: CollaboratorInvite


class ScheduledPostTarget(ResponseModel):
    """One account the post publishes to (§5.10 ScheduledPost.targets)."""

    social_account_id: uuid.UUID
    caption_override: str | None = None
    status: TargetStatusName
    platform_media_id: str | None = None
    permalink: str | None = None  # View on Instagram
    # A published Story only: when Instagram takes it down (24 hours after it went up).
    expires_at: datetime | None = None
    post_id: uuid.UUID | None = None  # the media_items row once published (Comments, analytics)
    published_at: datetime | None = None
    error: ErrorInfo | None = None  # Instagram's reason when failed (FR-PUB-06)
    # None when the post has no first comment or this target has not published.
    first_comment: FirstCommentResult | None = None
    # A published Instagram post with collaborators: each invite, read from Instagram and
    # refreshed for a few days; ``collaborators_checked_at`` is the last read (None: not yet).
    collaborators: list[CollaboratorResult] = Field(default_factory=list)
    collaborators_checked_at: datetime | None = None
    # A YouTube channel's choices (C-196); None for every other platform.
    options: YouTubeOptions | None = None
    # A YouTube channel's upload and video (C-196); None for every other platform.
    youtube: YouTubeTargetState | None = None


class ScheduledPostSummary(ResponseModel):
    """A post in the List view, on the calendar and in bulk results (UX-SCR-04)."""

    id: uuid.UUID
    status: ScheduledPostStatusName
    format: PostFormatName | None = None  # derived from the assets on save
    kind: PostKind = (
        "post"  # the composer's choice (GR-39): a Story draft keeps it before its media fits
    )
    caption: str
    # A draft's time, if it has one (a calendar click); always set once scheduled.
    publish_at: datetime | None = None
    published_at: datetime | None = None  # when the first target published
    thumbnail_url: str | None = None  # the first asset's
    asset_count: int
    targets: list[ScheduledPostTarget]
    created_at: datetime
    updated_at: datetime
    # GR-48: the last approval or send-back; ``review_note`` is the note sent back with a draft.
    review_note: str | None = None
    reviewed_at: datetime | None = None
    reviewed_by_user_id: uuid.UUID | None = None


class LinkedAutomation(ResponseModel):
    """A comment automation scoped to this post (FR-AUT-18, the composer's Automation step)."""

    id: uuid.UUID
    name: str
    status: AutomationStatusName
    trigger: TriggerName | None = None


class ChecklistItem(ResponseModel):
    """One line of the checklist (FR-PUB-10). A check that passes appears once; a failing check
    appears once per failing element, ``field`` naming it (for example ``asset_ids.2``), so each
    item links to its fix."""

    key: ChecklistKey
    ok: bool
    message: str  # what is wrong, or what passed ("Caption within 2,200 characters")
    field: str | None = None


class ScheduledPost(ScheduledPostSummary):
    """GET …/scheduled-posts/{id} (§5.10 ScheduledPost, UX-SCR-13): the composer's post."""

    first_comment: str | None = None
    # FR-PUB-07 (Instagram only): collaborator usernames, the location's Facebook Page id, and a
    # Reel's options (the cover is an uploaded image, ``cover_url``, or a frame at
    # ``cover_offset_ms``; the image wins).
    collaborators: list[str] = Field(default_factory=list)
    location_id: str | None = None
    cover_asset_id: uuid.UUID | None = None
    cover_url: str | None = None
    cover_offset_ms: int | None = None
    share_to_feed: bool = True
    audio_name: str | None = None
    # The largest video a post upload accepts, in MB (the ``post_video_max_mb`` setting).
    video_max_mb: int = 100
    assets: list[PostAsset]
    automations: list[LinkedAutomation]
    checklist: list[ChecklistItem]
    ready: bool  # every checklist item passes: Schedule and Publish now are enabled
    created_by_user_id: uuid.UUID | None = None


class ScheduledPostList(ResponseModel):
    items: list[ScheduledPostSummary]
    next_cursor: str | None = None


class TargetIn(RequestModel):
    """An account to publish to, with an optional caption for it alone. ``options``: a YouTube
    channel's choices (C-196), needed before the post is scheduled (the checklist's ``youtube``
    item); null for every other platform (else 422 on ``targets.{i}.options``)."""

    social_account_id: uuid.UUID
    caption_override: str | None = Field(default=None, max_length=STORED_CAPTION_MAX_CHARS)
    options: YouTubeOptions | None = None


class UserTagIn(RequestModel):
    """A tag on one of the post's photos (``asset_id`` must be in ``asset_ids``, else 422 on
    ``user_tags.{i}``); ``username`` with or without "@"."""

    asset_id: uuid.UUID
    username: str = Field(min_length=1, max_length=INSTAGRAM_USERNAME_MAX_CHARS + 1)
    x: float = Field(ge=0, le=1)
    y: float = Field(ge=0, le=1)


class ScheduledPostDraft(RequestModel):
    """POST …/scheduled-posts (a new draft) and PUT …/scheduled-posts/{id} (replace the whole
    editable post; the composer autosaves). Everything may be empty on a draft: the checklist says
    what is missing. Accounts must be this workspace's (else 422 on ``targets.{i}``), assets this
    workspace's post uploads (else 422 on ``asset_ids.{i}``).

    On a scheduled post (Update schedule) the saved result must still pass the checklist and
    ``publish_at`` must be set and at least 1 minute away (else 422 with every failing field);
    its targets stay pending."""

    targets: list[TargetIn] = Field(default_factory=list, max_length=10)
    asset_ids: list[uuid.UUID] = Field(default_factory=list, max_length=MAX_ASSETS)
    caption: str = Field(default="", max_length=STORED_CAPTION_MAX_CHARS)
    first_comment: str | None = Field(default=None, max_length=FIRST_COMMENT_MAX_CHARS)
    # A draft may keep a time (a calendar click); a scheduled post's time.
    publish_at: datetime | None = None
    # ``story``: the one image or video is published as a Story (GR-39; a Facebook Page's too,
    # C-131), without the caption or first comment (both are kept on the draft but never sent).
    # ``reel``: the one video is published to a Facebook Page as a Reel instead of a normal video
    # (C-131).
    kind: PostKind = "post"
    # FR-PUB-07, Instagram targets only (the checklist says where they don't apply). Usernames
    # with or without "@"; more than 3 is a field error on ``collaborators``.
    collaborators: list[HandleIn] = Field(default_factory=list, max_length=COLLABORATORS_MAX * 3)
    # The location: a Facebook Page id, or the Page's link (else 422 on ``location``).
    location: str | None = Field(default=None, max_length=300)
    user_tags: list[UserTagIn] = Field(default_factory=list, max_length=USER_TAGS_MAX)
    # A Reel's options (a single Instagram video): the cover is an uploaded image or a frame
    # offset in ms (the image wins); the audio name can be set only once on Instagram.
    cover_asset_id: uuid.UUID | None = None
    cover_offset_ms: int | None = Field(default=None, ge=0, le=900_000)
    share_to_feed: bool = True
    audio_name: str | None = Field(default=None, max_length=REEL_AUDIO_NAME_MAX_CHARS * 2)


class ScheduleRequest(RequestModel):
    """POST …/schedule and …/reschedule: at least 1 minute from now (else 422 on
    ``publish_at``)."""

    publish_at: datetime


class ApproveRequest(RequestModel):
    """POST …/approve (GR-48): keep the post's time, or give a new one (at least 1 minute away),
    or ``now`` to publish at once. A kept time that has passed is 409 conflict. The two YouTube
    answers (C-247) fill in what the post's YouTube channels have not answered."""

    publish_at: datetime | None = None
    now: bool = False
    made_for_kids: bool | None = None
    synthetic_media: bool | None = None


class SendBackRequest(RequestModel):
    """POST …/send-back (GR-48): an optional note the author sees on the draft."""

    note: str | None = Field(default=None, max_length=REVIEW_NOTE_MAX_CHARS)


class BulkScheduledPostRequest(RequestModel):
    """POST …/scheduled-posts/bulk (FR-PUB-14): ``shift`` moves each post by ``shift_minutes``
    (required, not 0), ``unschedule`` returns scheduled posts to draft, ``delete`` deletes."""

    ids: list[uuid.UUID] = Field(min_length=1, max_length=100)
    action: BulkActionName
    shift_minutes: int | None = Field(default=None, ge=-525_600, le=525_600)


class BulkSkipped(ResponseModel):
    """A post the action could not apply to, and why (``conflict``: publishing started or
    published; ``validation_error``: the shifted time would be less than 1 minute away)."""

    id: uuid.UUID
    code: str
    message: str


class BulkScheduledPostResult(ResponseModel):
    updated: list[ScheduledPostSummary]
    deleted_ids: list[uuid.UUID]
    skipped: list[BulkSkipped]


# ---- calendar


class CalendarMessage(ScheduledMessage):
    """A scheduled DM on the Messages layer (FR-SMS-02), with its account for the filter."""

    social_account_id: uuid.UUID


class CalendarSlot(ResponseModel):
    """A free posting time (FR-PUB-09): a dashed queue slot in the Week view. A slot is free when
    no scheduled or publishing post of the account is within 30 minutes of it."""

    social_account_id: uuid.UUID
    at: datetime


class CalendarAccount(ResponseModel):
    """The right rail (UX-SCR-04): posts published in the last 24 hours against the account's
    publishing limit, and its next free posting time (None without posting times)."""

    social_account_id: uuid.UUID
    published_24h: int
    publishing_limit: int
    next_free_at: datetime | None = None


class Calendar(ResponseModel):
    """GET …/calendar: the range's items, ``start`` to ``end`` (dates in the workspace time zone,
    both included). Layers not asked for come back empty."""

    timezone: str
    start: date
    end: date
    # Posts with a time in the range, drafts with a time included (drawn muted).
    posts: list[ScheduledPostSummary]
    # Scheduled DMs sending in the range; canceled ones are left out.
    messages: list[CalendarMessage]
    # Free posting times from now to the end of the range, soonest first.
    slots: list[CalendarSlot]
    accounts: list[CalendarAccount]


# ---- posting times (FR-PUB-09, UX-SCR-14)


class PostingSlot(ResponseModel):
    weekday: int  # 0 = Monday … 6 = Sunday
    local_time: time  # workspace time zone, whole minutes


class PostingSlotIn(RequestModel):
    weekday: int = Field(ge=0, le=6)
    local_time: time  # "18:00"; seconds must be 0


class PostingSlotsUpdate(RequestModel):
    """PUT …/social-accounts/{id}/posting-slots replaces the account's weekly times (duplicates
    collapse). Posts already scheduled keep their times."""

    slots: list[PostingSlotIn] = Field(max_length=168)


class PostingSlots(ResponseModel):
    social_account_id: uuid.UUID
    timezone: str
    slots: list[PostingSlot]  # by weekday, then time
    next_free_at: list[datetime]  # the next 5 free times, soonest first ("Add to queue" preview)


# ---- best times (GR-30, C-115)


class BestTimeDay(ResponseModel):
    """One weekday's suggestion. ``local_time`` is None when the account's history is too thin for
    this day (``posts`` is how many posts the suggested hour is based on, else 0)."""

    weekday: int  # 0 = Monday … 6 = Sunday
    local_time: time | None = None  # workspace time zone, on the hour
    posts: int = 0
    # How much better than the account's typical post the posts at this time did, in percent.
    lift_percent: int | None = None


class BestTimes(ResponseModel):
    """GET …/social-accounts/{id}/best-times: a suggested posting time per weekday, worked out
    from the account's own posts (never by an AI model). ``enough_history`` is false, and every
    day empty, until the account has ``min_posts`` posts with known engagement. Cached for a few
    hours."""

    social_account_id: uuid.UUID
    timezone: str
    enough_history: bool
    sample_size: int  # posts used
    min_posts: int  # posts needed
    method: str  # one sentence saying how the times were chosen
    days: list[BestTimeDay]  # seven, Monday first
    computed_at: datetime


# ---- hashtag groups (FR-PUB-12, UX-SCR-14)


class HashtagGroup(ResponseModel):
    id: uuid.UUID
    name: str
    hashtags: list[str]  # without "#", lowercase, in the order saved
    created_at: datetime
    updated_at: datetime


class HashtagGroupList(ResponseModel):
    """Every group of the workspace, by name."""

    items: list[HashtagGroup]


class HashtagGroupCreate(RequestModel):
    """A name unique in the workspace ignoring case (else 422 on ``name``); 1 to 30 hashtags
    (duplicates collapse)."""

    name: str = Field(min_length=1, max_length=HASHTAG_GROUP_NAME_MAX_CHARS)
    hashtags: list[Hashtag] = Field(min_length=1, max_length=MAX_HASHTAGS)


class HashtagGroupPatch(RequestModel):
    name: str | None = Field(default=None, min_length=1, max_length=HASHTAG_GROUP_NAME_MAX_CHARS)
    hashtags: list[Hashtag] | None = Field(default=None, min_length=1, max_length=MAX_HASHTAGS)


# ---- media library (FR-PUB-13)


class MediaAssetList(ResponseModel):
    """Newest first."""

    items: list[MediaAssetOut]
    next_cursor: str | None = None


# ---- AI caption and hashtags (FR-PUB-02, T7.4)


class CaptionRequest(RequestModel):
    """POST …/ai/caption: ``write`` a caption from ``brief`` (what the post is about), or
    ``improve`` the ``caption`` given (required then). Written in the workspace's brand voice;
    costs AI credits (caption_generation)."""

    mode: Literal["write", "improve"] = "write"
    brief: str | None = Field(default=None, max_length=500)
    caption: str | None = Field(default=None, max_length=CAPTION_MAX_CHARS)


class CaptionSuggestion(ResponseModel):
    caption: str  # at most 2,200 characters


class HashtagSuggestionRequest(RequestModel):
    """POST …/ai/hashtags: hashtags for the caption, leaving out those already in it and in
    ``exclude``; costs AI credits (caption_generation)."""

    caption: str = Field(min_length=1, max_length=CAPTION_MAX_CHARS)
    count: int = Field(default=SUGGESTED_HASHTAGS_MAX, ge=1, le=SUGGESTED_HASHTAGS_MAX)
    exclude: list[Hashtag] = Field(default_factory=list, max_length=MAX_HASHTAGS)


class HashtagSuggestion(ResponseModel):
    hashtags: list[str]  # without "#", lowercase, at most ``count``
