"""Edit a published post's text from its page (C-243). YouTube: any video's title and description.
Facebook: the text of a Page post Amplychat published, since Facebook lets an app change only its
own posts; its videos and Reels have no documented edit. Instagram has no edit at all. The platform
changes first, then the stored caption; the caller commits with ``commit_and_publish``. Refusals
and the YouTube units are those of the comment actions."""

from __future__ import annotations

import uuid

from redis.asyncio import Redis
from sqlalchemy.ext.asyncio import AsyncSession

from socialhood.errors import ApiError, FieldError
from socialhood.models.connections import SocialAccount
from socialhood.models.media import MediaItem
from socialhood.models.publishing import YOUTUBE_DESCRIPTION_MAX_BYTES
from socialhood.platforms.capabilities import Capability
from socialhood.platforms.deps import PlatformDeps
from socialhood.platforms.errors import PlatformError
from socialhood.platforms.facebook.adapter import FacebookAdapter
from socialhood.platforms.youtube.adapter import YouTubeAdapter
from socialhood.repositories import scheduled_posts
from socialhood.repositories import social_accounts as accounts
from socialhood.schemas.posts import PostText, PostTextUpdate
from socialhood.services.comments import views
from socialhood.services.comments.actions import _account, _refused, _spend_units
from socialhood.services.comments.queries import post_or_404

NOT_EDITABLE = "This post can't be edited from Amplychat. Edit it in the platform's own app."


async def editable(session: AsyncSession, item: MediaItem) -> bool:
    acct = await accounts.get(session, item.social_account_id)
    if acct is None:
        return False
    if acct.platform == "youtube":
        return True
    # A Page post's id is "{page}_{post}"; a video's or Reel's has no "_".
    return (
        acct.platform == "facebook"
        and "_" in item.platform_media_id
        and item.media_type != "story"
        and await scheduled_posts.published_here(session, acct.id, item.platform_media_id)
    )


async def _open(
    session: AsyncSession, deps: PlatformDeps, post_id: uuid.UUID
) -> tuple[MediaItem, SocialAccount, YouTubeAdapter | FacebookAdapter]:
    item = await post_or_404(session, post_id)
    if not await editable(session, item):
        raise ApiError("capability_unavailable", NOT_EDITABLE)
    acct, adapter = await _account(session, deps, item, Capability.PUBLISH, sends=True)
    if not isinstance(adapter, YouTubeAdapter | FacebookAdapter):  # the sandbox Page
        raise ApiError("capability_unavailable", NOT_EDITABLE)
    return item, acct, adapter


async def read(
    session: AsyncSession, redis: Redis, deps: PlatformDeps, post_id: uuid.UUID
) -> PostText:
    item, acct, adapter = await _open(session, deps, post_id)
    if isinstance(adapter, FacebookAdapter):
        return PostText(text=item.caption or "")
    try:
        title, text = await adapter.post_text(acct, item.platform_media_id)
    except PlatformError as error:
        raise await _refused(session, redis, acct, error) from error
    return PostText(title=title, text=text)


def _check(platform: str, body: PostTextUpdate) -> tuple[str, str]:
    """The title and text to send, or 422 with what is wrong."""
    title, text = (body.title or "").strip(), body.text.strip()
    errors: list[FieldError] = []
    if platform == "youtube":
        if not title:
            errors.append(FieldError("title", "Add a title."))
        elif "<" in title or ">" in title:
            errors.append(FieldError("title", "YouTube titles can't contain < or >."))
        if "<" in text or ">" in text:
            errors.append(FieldError("text", "YouTube descriptions can't contain < or >."))
        elif len(text.encode()) > YOUTUBE_DESCRIPTION_MAX_BYTES:
            errors.append(FieldError("text", "This description is too long for YouTube."))
    elif not text:
        errors.append(FieldError("text", "Add some text."))
    if errors:
        raise ApiError("validation_error", errors=errors)
    return title, text


async def edit(
    session: AsyncSession,
    redis: Redis,
    deps: PlatformDeps,
    post_id: uuid.UUID,
    body: PostTextUpdate,
) -> None:
    item, acct, adapter = await _open(session, deps, post_id)
    title, text = _check(acct.platform, body)
    await _spend_units(redis, acct)
    try:
        if isinstance(adapter, FacebookAdapter):
            await adapter.edit_post(acct, item.platform_media_id, text)
        else:
            await adapter.edit_post(acct, item.platform_media_id, title=title, text=text)
    except PlatformError as error:
        raise await _refused(session, redis, acct, error) from error
    item.caption = text or None
    await session.flush()
    views.queue_post(session, item)
