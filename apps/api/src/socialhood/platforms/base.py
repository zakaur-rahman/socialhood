"""The platform interface (TR-PL-01). Services never build Graph URLs and never branch on platform
names: they get an adapter and check its capabilities (TR-PL-11).

Methods arrive with the phase that needs them: P2 tokens, webhooks and profiles; P3 sending,
read receipts, media download, and the post and conversation lists used by sync and backfill;
P4 link buttons, private replies, public comment replies and single posts for comment intake;
P6 comment backfill and moderation, live counts and insights; P7 publishing.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import asdict, dataclass, field
from datetime import date, datetime
from typing import Literal, Protocol, runtime_checkable

from socialhood.models.connections import SocialAccount
from socialhood.platforms.capabilities import Capability
from socialhood.platforms.details import MediaDetails
from socialhood.platforms.events import InboundComment, InboundMediaRef, InboundMessage


@dataclass(frozen=True)
class TokenGrant:
    access_token: str
    expires_at: datetime | None


@dataclass(frozen=True)
class ContactProfile:
    name: str | None
    username: str | None
    profile_picture_url: str | None
    follows_business: bool | None = None  # Instagram's is_user_follow_business (FR-AUT-22)
    # A picture only we can fetch (Telegram's file id): services/ingest_followups stores a copy.
    picture_media_id: str | None = None


@dataclass(frozen=True, kw_only=True)
class OutboundAttachment:
    type: Literal["image", "video", "audio", "file", "sticker"]
    url: str  # a public URL the platform can fetch (our storage)
    filename: str | None = None
    mime_type: str | None = None


@dataclass(frozen=True, kw_only=True)
class OutboundTemplate:
    name: str
    language: str
    params: tuple[str, ...] = ()


@dataclass(frozen=True, kw_only=True)
class OutboundButton:
    """A link button (FR-AUT-13): Instagram's button template."""

    title: str  # up to 20 characters
    url: str  # https


@dataclass(frozen=True, kw_only=True)
class OutboundQuickReply:
    """A quick reply (tap first, FR-AUT-21): Instagram's quick_replies, content_type text.
    Not shown on desktop, so a typed reply must work too."""

    title: str  # up to 20 characters
    payload: str  # comes back as message.quick_reply.payload


@dataclass(frozen=True, kw_only=True)
class OutboundProducts:
    """A WhatsApp product or product-list message (GR-33): the catalogue's id and the retailer ids
    to show. ``text`` of the message is its body. A list has a header and titled sections."""

    type: Literal["product", "product_list"]
    catalog_id: str
    retailer_id: str | None = None  # a product message
    header: str | None = None  # a list's header (required by WhatsApp)
    footer: str | None = None
    sections: tuple[tuple[str, tuple[str, ...]], ...] = ()  # (title, retailer ids)


@dataclass(frozen=True, kw_only=True)
class OutboundMessage:
    """One platform send: text, one attachment, a built-in sticker (Instagram's heart) or
    (WhatsApp) a template."""

    text: str | None = None
    attachment: OutboundAttachment | None = None
    template: OutboundTemplate | None = None
    sticker: Literal["like_heart"] | None = None
    buttons: tuple[OutboundButton, ...] = ()  # with text: sent as one button-template message
    quick_replies: tuple[OutboundQuickReply, ...] = ()  # with text, not with buttons
    human_agent: bool = False  # Instagram HUMAN_AGENT tag (TR-PL-04)
    products: OutboundProducts | None = None  # WhatsApp product messages (GR-33)
    reply_to: str | None = None  # GR-42: the platform id of the message this one quotes


@dataclass(frozen=True)
class SendResult:
    platform_message_id: str | None


@dataclass(frozen=True)
class MediaDownload:
    content: bytes
    mime_type: str | None


@dataclass(frozen=True)
class IceBreaker:
    """A conversation starter (GR-11): the question shown in a new chat and the payload a tap
    comes back with."""

    question: str
    payload: str


@dataclass(frozen=True, kw_only=True)
class PlatformMedia:
    platform_media_id: str
    media_type: Literal["image", "video", "carousel", "reel", "story"]
    caption: str | None
    media_url: str | None
    thumbnail_url: str | None
    permalink: str | None
    posted_at: datetime
    like_count: int | None = None
    comments_count: int | None = None


@dataclass(frozen=True, kw_only=True)
class PlatformThread:
    """A conversation from the platform's history, for backfill (FR-CON-01)."""

    platform_conversation_id: str
    contact_ref: str
    contact_username: str | None
    messages: tuple[InboundMessage, ...] = field(default_factory=tuple)  # oldest first


@dataclass(frozen=True, kw_only=True)
class PlatformComment(InboundComment):
    """A comment read from the platform for backfill (FR-CMT-01). It has the webhook event's
    fields, so it goes through the same intake (F-12), plus what only a read returns."""

    like_count: int = 0
    hidden: bool = False


@dataclass(frozen=True)
class CommentPage:
    """One page of a post's comments, replies included (their ``parent_id`` set)."""

    comments: tuple[PlatformComment, ...]
    next_cursor: str | None = None  # None on the last page


@dataclass(frozen=True, kw_only=True)
class MediaCounts:
    """A post's live counts (every snapshot, FR-ANL-01; refreshing like_count and
    comments_count on media_items). None: the platform did not say."""

    like_count: int | None = None
    comments_count: int | None = None


def _known(values: dict[str, int | None]) -> dict[str, int]:
    return {name: value for name, value in values.items() if value is not None}


@dataclass(frozen=True, kw_only=True)
class MediaInsights:
    """A post's lifetime insights at the moment of the call (FR-ANL-01). Field names are the
    PostMetric keys of ``post_metric_snapshots.metrics``; None: not given for this media type or
    not available yet."""

    reach: int | None = None
    views: int | None = None
    likes: int | None = None
    comments: int | None = None
    shares: int | None = None
    saves: int | None = None
    total_interactions: int | None = None
    profile_visits: int | None = None
    follows: int | None = None
    # Instagram Stories only: replies and the taps and swipes through the Story.
    replies: int | None = None
    taps_forward: int | None = None
    taps_back: int | None = None
    swipes_forward: int | None = None
    exits: int | None = None
    # Facebook Page posts only: clicks on the post.
    clicks: int | None = None
    # YouTube Analytics (the scope may not be granted); the first two also for Instagram Reels.
    watch_minutes: int | None = None
    avg_view_seconds: int | None = None
    avg_view_percent: int | None = None
    # Instagram Reels only: % of views that left in the first 3 seconds.
    skip_rate: int | None = None

    def metrics(self) -> dict[str, int]:
        """The known values, as stored in a snapshot's ``metrics``."""
        return _known(asdict(self))


@dataclass(frozen=True, kw_only=True)
class AccountInsights:
    """One day of an account's metrics (FR-ANL-01). ``followers_count`` is read from the account
    fields and is known without the insights scope; the rest are the AccountMetric keys of
    ``account_daily_metrics.metrics`` and stay None without it."""

    followers_count: int | None = None
    reach: int | None = None
    views: int | None = None
    accounts_engaged: int | None = None
    total_interactions: int | None = None
    follows: int | None = None
    unfollows: int | None = None
    profile_links_taps: int | None = None
    watch_minutes: int | None = None  # YouTube Analytics only

    def metrics(self) -> dict[str, int]:
        """The known insight values, as stored in ``account_daily_metrics.metrics``."""
        values = asdict(self)
        values.pop("followers_count")
        return _known(values)


# ---- P7 publishing (T7.2; FR-PUB-05)


@dataclass(frozen=True, kw_only=True)
class UserTag:
    """An Instagram account tagged on an image at a point (fractions of its width and height,
    from the top left, 0 to 1)."""

    username: str
    x: float
    y: float


@dataclass(frozen=True, kw_only=True)
class PublishExtras:
    """Instagram's optional container fields (FR-PUB-07, C-134). ``collaborators`` and
    ``location_id`` go on feed images, Reels and carousel containers; ``user_tags`` on images;
    the cover and audio name on Reels. Other platforms ignore them."""

    collaborators: tuple[str, ...] = ()
    location_id: str | None = None
    user_tags: tuple[UserTag, ...] = ()
    cover_url: str | None = None  # a Reel's cover image (wins over thumb_offset_ms)
    thumb_offset_ms: int | None = None  # a Reel's cover frame, in ms from the start
    audio_name: str | None = None


@dataclass(frozen=True, kw_only=True)
class CollaboratorStatus:
    """A collaborator's invite on a published post (Instagram's ``invite_status``)."""

    username: str
    status: Literal["pending", "accepted"]


@dataclass(frozen=True, kw_only=True)
class ContainerMedia:
    """One image or video for a container: a public URL the platform fetches (our storage's
    delivery URL: JPEG images, H.264 MP4 video; TR-MED-02)."""

    kind: Literal["image", "video"]
    url: str
    # Instagram user tags on an image (FR-PUB-07); a carousel's go on its image children.
    user_tags: tuple[UserTag, ...] = ()


# A container's processing state (Instagram's status_code). FINISHED: ready to publish; ERROR and
# EXPIRED (not published within 24 h) are final; PUBLISHED: already published.
ContainerStatusCode = Literal["IN_PROGRESS", "FINISHED", "ERROR", "EXPIRED", "PUBLISHED"]


@dataclass(frozen=True, kw_only=True)
class ContainerStatus:
    status_code: ContainerStatusCode
    # Instagram's ``status`` text: why an ERROR happened, when it says (the target's error).
    detail: str | None = None


@dataclass(frozen=True, kw_only=True)
class PublishingQuota:
    """The account's content_publishing_limit: posts published through the API in the rolling
    window (24 h) against its limit. A carousel counts once."""

    used: int
    limit: int
    window_s: int = 86_400

    @property
    def remaining(self) -> int:
        return max(0, self.limit - self.used)


@runtime_checkable
class SentMessages(Protocol):
    """What an adapter adds where the platform lets us change what we sent and show that a reply
    is coming (Telegram, C-240). Check the account's EDIT_SENT and UNSEND first."""

    async def edit_message(
        self, acct: SocialAccount, recipient_ref: str, platform_message_id: str, text: str
    ) -> None: ...

    async def unsend_message(self, acct: SocialAccount, platform_message_id: str) -> None: ...

    async def show_typing(self, acct: SocialAccount, recipient_ref: str) -> None: ...


class PlatformAdapter(Protocol):
    platform: str

    def capabilities_for(self, acct: SocialAccount) -> frozenset[Capability]: ...

    async def refresh_token(self, acct: SocialAccount) -> TokenGrant: ...

    async def subscribe_webhooks(self, acct: SocialAccount) -> None: ...

    async def fetch_contact_profile(
        self, acct: SocialAccount, platform_user_id: str
    ) -> ContactProfile | None: ...

    async def send_message(
        self, acct: SocialAccount, recipient_ref: str, message: OutboundMessage
    ) -> SendResult: ...

    async def mark_read(
        self, acct: SocialAccount, recipient_ref: str, *, message_ref: str | None = None
    ) -> None:
        """Mark the conversation seen. Instagram needs the contact (``recipient_ref``); WhatsApp
        needs the latest inbound message (``message_ref``)."""
        ...

    async def react(
        self,
        acct: SocialAccount,
        recipient_ref: str,
        platform_message_id: str,
        emoji: str | None,
    ) -> None:
        """React to a message in the chat with ``recipient_ref`` (GR-42); None removes our
        reaction. Raises ``reaction_not_supported`` where the platform can't, or not with this
        emoji."""
        ...

    async def download_media(self, acct: SocialAccount, ref: InboundMediaRef) -> MediaDownload: ...

    async def list_media(self, acct: SocialAccount, *, limit: int = 25) -> list[PlatformMedia]: ...

    async def list_stories(self, acct: SocialAccount) -> list[PlatformMedia]:
        """The account's live stories (the last 24 hours), newest first (GR-06). Empty where the
        platform has no stories."""
        ...

    async def get_media(self, acct: SocialAccount, media_ref: str) -> PlatformMedia | None:
        """One of the account's posts, for a comment on a post we have not synced (F-12)."""
        ...

    async def set_ice_breakers(
        self, acct: SocialAccount, starters: Sequence[IceBreaker]
    ) -> list[IceBreaker]:
        """Replace the account's conversation starters (GR-11); none clears them. Returns what
        the platform now shows. Instagram allows up to 4; WhatsApp has none
        (``capability_unavailable``)."""
        ...

    async def list_threads(
        self, acct: SocialAccount, *, limit: int = 20
    ) -> list[PlatformThread]: ...

    async def private_reply(
        self, acct: SocialAccount, comment_ref: str, message: OutboundMessage
    ) -> SendResult:
        """A DM to a comment's author, addressed by the comment (Instagram: one per comment,
        within 7 days; FR-AUT-10). Text, with link buttons if any; no attachments."""
        ...

    async def reply_to_comment(
        self, acct: SocialAccount, comment_ref: str, text: str
    ) -> str | None:
        """A public reply under the comment; returns the reply's platform id."""
        ...

    # ---- P6: comment backfill (T6.1), moderation (T6.2 auto-hide, T6.3 actions), live counts and
    # insights (T6.5). Accounts without comments or posts raise capability_unavailable.

    async def list_comments(
        self, acct: SocialAccount, media_ref: str, *, cursor: str | None = None
    ) -> CommentPage:
        """One page of a post's comments for the backfill on connect (FR-CMT-01: 25 recent posts,
        up to 200 comments each). Pass the previous page's ``next_cursor`` for the next."""
        ...

    async def hide_comment(self, acct: SocialAccount, comment_ref: str) -> None:
        """Hide a comment on the account's post (FR-CMT-04, FR-CMT-05 auto-hide)."""
        ...

    async def unhide_comment(self, acct: SocialAccount, comment_ref: str) -> None: ...

    async def delete_comment(self, acct: SocialAccount, comment_ref: str) -> None:
        """Delete a comment on the account's post. Already deleted counts as done."""
        ...

    async def get_media_counts(self, acct: SocialAccount, media_ref: str) -> MediaCounts | None:
        """A post's live like and comment counts; None when the post no longer exists."""
        ...

    async def get_media_insights(
        self, acct: SocialAccount, media_ref: str, *, media_type: str
    ) -> MediaInsights:
        """A post's insights now (needs Capability.POST_INSIGHTS). ``media_type`` is the stored
        MediaType: Instagram's valid metrics differ between Reels, feed posts and carousels."""
        ...

    async def get_media_details(
        self,
        acct: SocialAccount,
        media_ref: str,
        *,
        media_type: str,
        posted_at: datetime,
        permalink: str | None = None,
    ) -> MediaDetails:
        """What the platform gives about one post beyond its totals (C-234; needs
        Capability.POST_INSIGHTS)."""
        ...

    async def get_account_insights(
        self, acct: SocialAccount, day: date, *, tz: str = "UTC"
    ) -> AccountInsights:
        """The account's followers now and its insights for ``day``, a date in the IANA time
        zone ``tz`` (the workspace's). Insights need Capability.ACCOUNT_INSIGHTS; without it only
        ``followers_count`` is filled."""
        ...

    # ---- P7: publishing (T7.2; FR-PUB-05, F-13). Accounts without Capability.PUBLISH raise
    # capability_unavailable. Creating a container may be retried (an unpublished container expires
    # after 24 h); publishing and commenting are writes: a lost answer is delivery_unknown
    # (platforms.outcome.for_write), never retried blindly.

    async def get_publishing_quota(self, acct: SocialAccount) -> PublishingQuota:
        """The account's publishing quota now, read before creating containers (FR-PUB-05)."""
        ...

    async def create_image_container(
        self,
        acct: SocialAccount,
        *,
        image_url: str,
        caption: str,
        extras: PublishExtras | None = None,
    ) -> str:
        """A single-image post's container; returns its id. ``extras``: Instagram's
        collaborators, location and user tags (FR-PUB-07)."""
        ...

    async def create_reel_container(
        self,
        acct: SocialAccount,
        *,
        video_url: str,
        caption: str,
        share_to_feed: bool = True,
        page_reel: bool = False,
        extras: PublishExtras | None = None,
    ) -> str:
        """A Reel's container (single videos publish as Reels, shown in the feed too); returns
        its id. The video processes on the platform: poll ``get_container_status``. A Facebook
        Page publishes the video as a normal video unless ``page_reel`` (the composer's Reel
        choice, C-131); Instagram ignores it."""
        ...

    async def create_story_container(self, acct: SocialAccount, media: ContainerMedia) -> str:
        """A Story's container (GR-39): one image or video, no caption; returns its id. A video
        processes on the platform: poll ``get_container_status``. Instagram, and Facebook Pages
        (C-131)."""
        ...

    async def create_carousel_item(self, acct: SocialAccount, media: ContainerMedia) -> str:
        """One child of a carousel, image or video; returns its id. Children are created in
        order, before the carousel."""
        ...

    async def create_carousel_container(
        self,
        acct: SocialAccount,
        *,
        children: Sequence[str],
        caption: str,
        extras: PublishExtras | None = None,
    ) -> str:
        """The carousel's container from its 2 to 10 children, in order; returns its id."""
        ...

    async def list_collaborators(
        self, acct: SocialAccount, media_ref: str
    ) -> list[CollaboratorStatus]:
        """A published post's collaborators with their invite status (FR-PUB-07). Empty where
        the platform has none."""
        ...

    async def get_container_status(
        self, acct: SocialAccount, container_ref: str
    ) -> ContainerStatus:
        """A container's processing state (at most one call a minute per container)."""
        ...

    async def create_text_container(self, acct: SocialAccount) -> str:
        """A post with only text (GR-30; Facebook Pages): the text goes with ``publish_container``.
        Returns its reference."""
        ...

    async def publish_container(
        self, acct: SocialAccount, container_ref: str, *, caption: str = ""
    ) -> str:
        """Publish a FINISHED container; returns the new post's platform media id. After
        delivery_unknown, ``get_container_status`` tells whether it went out (PUBLISHED: find the
        post with ``find_published_media``; FINISHED: publishing again is safe on Instagram).
        ``caption`` is the post's text for platforms that take it at publish time (Facebook
        Pages); Instagram has it on the container already. A Facebook Page can't tell from the
        status whether a lost answer published, so the jobs never retry it there."""
        ...

    async def get_published_media(
        self, acct: SocialAccount, media_ref: str, *, story: bool = False
    ) -> PlatformMedia | None:
        """The post just published, read back: its permalink and the fields media_items stores.
        None when the platform does not return it (yet). A Story is read with the fields Stories
        have."""
        ...

    async def find_published_media(
        self,
        acct: SocialAccount,
        container_ref: str,
        *,
        caption: str,
        published_after: datetime,
        story: bool = False,
    ) -> PlatformMedia | None:
        """The post a PUBLISHED container became, when the publish answer was lost: the account's
        recent posts matched on caption and time (a Story: the account's live stories, matched on
        time alone). None when it is not found."""
        ...

    async def post_comment(self, acct: SocialAccount, media_ref: str, text: str) -> str | None:
        """A comment by the account on its own post (the first comment, FR-PUB-11); returns the
        comment's platform id."""
        ...
