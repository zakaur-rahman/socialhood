"""Scheduled posts and their lifecycle (T7.1; F-13, FR-PUB-01, FR-PUB-04, FR-PUB-08, FR-PUB-09,
FR-PUB-10, FR-PUB-14; C-043).

- A post is created as a draft; its accounts are its targets, ``pending`` from the start. PUT
  replaces the editable post (autosave, Update schedule, Edit and retry); the format is derived
  from the assets on every save (§5.7). Accounts must be this workspace's and assets its post
  uploads, else 422 on ``targets.{i}`` / ``asset_ids.{i}``; everything else a draft may lack is
  the checklist's business.
- Schedule, Add to queue and Publish now run the checklist (FR-PUB-10) at the time they set and
  refuse with every failing item as a field error (so an invalid format is a 422 naming
  ``asset_ids``); then the post counts once per billing period against scheduled_posts_monthly
  (``counted_at``, 402 quota_exceeded past it) and becomes ``scheduled``.
- A post can be edited, unscheduled or moved while it is a draft or scheduled; once a target is
  claimed the post is ``publishing`` and those are 409 conflict. PUT on a failed or canceled post
  makes it a draft again, its targets pending. Delete works in any status but publishing; links of
  automations that already have their published post are kept (C-043).
- Publish now sets ``publish_at`` to now and hands the pending targets to the publishing jobs
  (``publish_target`` by name, T7.3) after the commit.
- YouTube (C-196): a target's ``options`` are a YouTube channel's only (422 on
  ``targets.{i}.options`` elsewhere). A post for YouTube channels only with an empty tray is the
  direct route: its format is a single video (``reel``) and its video goes straight to YouTube
  (services/post_publishing/youtube_direct.py). Every change queues a sync of its direct uploads
  for after the commit; a video no target holds any more (a channel removed, the post deleted,
  Edit and retry, another platform or tray media added) is deleted from YouTube then.

- Approval (GR-48): when the workspace's posts need approval, a member without
  publishing.manage (an agent, ``Env.needs_approval``) may change only drafts and posts waiting
  for approval; their Schedule, Add to queue and Publish now run the same checklist but leave the
  post ``pending_approval`` at that time (not counted yet, never claimed by the dispatcher), and
  owners and admins are told. ``approve`` schedules it as Schedule does (409 when its kept time has
  passed); ``send_back`` makes it a draft with a note for its author. Turning the switch off
  leaves waiting posts waiting until an owner or admin acts on them.

Every change queues ``scheduled_post.updated`` (views.publish_updated); nothing here commits.
"""

from __future__ import annotations

import dataclasses
import uuid
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import UTC, datetime, time, timedelta
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from socialhood.auth.permissions import Permission, has_permission
from socialhood.billing.entitlements import quota_error
from socialhood.billing.plans import current_plan, entitlement
from socialhood.errors import ApiError, FieldError
from socialhood.models.billing import UsageMetric
from socialhood.models.connections import SocialAccount
from socialhood.models.identity import Role, User, Workspace
from socialhood.models.media import AssetPurpose, MediaAsset
from socialhood.models.notifications import NotificationType, Severity
from socialhood.models.publishing import (
    COLLABORATORS_MAX,
    MIN_SCHEDULE_LEAD,
    REEL_AUDIO_NAME_MAX_CHARS,
    USER_TAGS_MAX_PER_IMAGE,
    PostFormat,
    ScheduledPostAsset,
    ScheduledPostStatus,
    ScheduledPostTarget,
    TargetStatus,
)
from socialhood.models.publishing import ScheduledPost as PostRow
from socialhood.observability.logging import get_logger
from socialhood.platforms.deps import PlatformDeps
from socialhood.repositories import scheduled_posts as repo
from socialhood.repositories import usage
from socialhood.schemas.publishing import (
    BulkScheduledPostRequest,
    BulkScheduledPostResult,
    BulkSkipped,
    ScheduledPost,
    ScheduledPostDraft,
    ScheduledPostList,
    ScheduledPostView,
    TargetIn,
)
from socialhood.services import notifications
from socialhood.services.conversations import decode_cursor, encode_cursor
from socialhood.services.post_publishing import collaborators, youtube_direct
from socialhood.services.scheduled_posts import rules, slots, views

log = get_logger(__name__)

P = ScheduledPostStatus
EDITABLE = (P.DRAFT, P.SCHEDULED)
RETRYABLE = (P.FAILED, P.CANCELED)  # PUT makes them drafts again (Edit and retry)
PUBLISHED = (P.PUBLISHED, P.PARTIALLY_PUBLISHED)
DIDNT_PUBLISH = "This post didn't publish. Edit it to try again."
DRAFT_NOT_MOVED = "This post is a draft. Schedule it instead."
NO_TIME = "Pick a time at least 1 minute from now."
# GR-48: what a member whose posts need approval may change.
SUBMITTABLE = (P.DRAFT, P.PENDING_APPROVAL)
WAITING = "This post is waiting for approval."
NOT_WAITING = "This post isn't waiting for approval."
APPROVERS_ONLY = "Only an owner or admin can change a scheduled post."
TIME_PASSED = "This post's time has passed. Pick a new time or publish it now."


@dataclass(frozen=True)
class Env:
    """What every change needs besides the session."""

    deps: PlatformDeps
    now: datetime
    timezone: str = "UTC"
    # GR-48: the acting member's posts wait for approval (``needs_approval``).
    needs_approval: bool = False
    # C-247: the AI app that prepared the post. It waits for approval whatever the workspace's
    # setting, and its two YouTube questions stay open for the person who approves it.
    prepared_by: str | None = None


def needs_approval(workspace: Workspace, role: Role) -> bool:
    """GR-48: the workspace asks for approval and the member can't publish on their own."""
    return workspace.posts_need_approval and not has_permission(role, Permission.PUBLISHING_MANAGE)


def _conflict(status: str, *, draft: str = rules.NOT_SCHEDULED) -> ApiError:
    if status == P.PENDING_APPROVAL:
        return ApiError("conflict", WAITING)
    if status == P.PUBLISHING:
        return ApiError("conflict", rules.PUBLISHING_STARTED)
    if status in PUBLISHED:
        return ApiError("conflict", rules.ALREADY_PUBLISHED)
    if status in RETRYABLE:
        return ApiError("conflict", DIDNT_PUBLISH)
    return ApiError("conflict", draft)


def utc(at: datetime) -> datetime:
    """A time without a zone is UTC (TR-API-02)."""
    return at.replace(tzinfo=UTC) if at.tzinfo is None else at.astimezone(UTC)


async def _locked(session: AsyncSession, scheduled_post_id: uuid.UUID) -> PostRow:
    post = await repo.get(session, scheduled_post_id, for_update=True)
    if post is None:
        raise ApiError("not_found")
    return post


def _require_changeable(post: PostRow, env: Env, allowed: Sequence[str] = EDITABLE) -> None:
    """409 when the post's status doesn't allow the change; for a member whose posts need
    approval (GR-48), only drafts and waiting posts, else 403 on a post they could otherwise
    change."""
    if env.needs_approval and post.status not in SUBMITTABLE:
        if post.status in allowed:
            raise ApiError("forbidden", APPROVERS_ONLY)
        raise _conflict(post.status)
    if not env.needs_approval and post.status not in allowed:
        raise _conflict(post.status)


async def _reload(session: AsyncSession, posts: Sequence[PostRow]) -> None:
    """Server-set columns (defaults, timestamps) back onto the loaded posts."""
    if posts:
        await session.flush()
        await session.execute(
            select(PostRow)
            .where(PostRow.id.in_([p.id for p in posts]))
            .execution_options(populate_existing=True)
        )


async def _changed(session: AsyncSession, post: PostRow, env: Env) -> ScheduledPost:
    await _reload(session, [post])
    await youtube_direct.queue_changed(session, [post.id])
    [out] = await views.publish_updated(session, [post], deps=env.deps, now=env.now)
    return out


# ---------------------------------------------------------------- reads


async def list_posts(
    session: AsyncSession,
    *,
    view: ScheduledPostView,
    account_ids: Sequence[uuid.UUID] | None,
    cursor: str | None,
    limit: int,
) -> ScheduledPostList:
    """The List view's tabs (UX-SCR-04): scheduled soonest first; drafts by last edit; published
    and failed newest first."""
    rows = await repo.list_view(
        session,
        view=view,
        account_ids=account_ids,
        after=decode_cursor(cursor) if cursor else None,
        limit=limit + 1,
    )
    page = rows[:limit]
    return ScheduledPostList(
        items=await views.summaries(session, page),
        next_cursor=(
            encode_cursor(repo.view_time(view, page[-1]), page[-1].id)
            if len(rows) > limit
            else None
        ),
    )


async def get(session: AsyncSession, scheduled_post_id: uuid.UUID, env: Env) -> ScheduledPost:
    post = await repo.get(session, scheduled_post_id)
    if post is None:
        raise ApiError("not_found")
    return await views.post_out(session, post, deps=env.deps, now=env.now)


# ---------------------------------------------------------------- saving a draft


@dataclass(frozen=True)
class _Checked:
    accounts: dict[uuid.UUID, SocialAccount]
    assets: list[MediaAsset]
    # FR-PUB-07 (C-134), as stored: usernames, the location's Page id, each asset's user tags,
    # the Reel's cover upload and audio name.
    collaborators: list[str]
    location_id: str | None
    tags: dict[uuid.UUID, list[dict[str, Any]]]
    cover: MediaAsset | None
    audio_name: str | None


def _check_extras(
    body: ScheduledPostDraft, assets: dict[uuid.UUID, MediaAsset]
) -> tuple[list[str], str | None, dict[uuid.UUID, list[dict[str, Any]]], str | None]:
    """The extras as stored, or every problem as a field error: usernames are valid and appear
    once, at most 3 collaborators, the location is a Page id or link, tags sit on this post's
    photos (up to 20 each), the audio name fits."""
    errors: list[FieldError] = []
    names: list[str] = []
    for raw in body.collaborators:
        name = rules.normalize_username(raw)
        if name is None:
            errors.append(FieldError("collaborators", f"{raw} is not a valid Instagram username."))
        elif name not in names:
            names.append(name)
    if len(names) > COLLABORATORS_MAX:
        errors.append(
            FieldError("collaborators", f"Add at most {COLLABORATORS_MAX} collaborators.")
        )
    location = None
    if body.location and body.location.strip():
        location = rules.parse_location(body.location)
        if location is None:
            errors.append(FieldError("location", rules.LOCATION_HELP))
    tags: dict[uuid.UUID, list[dict[str, Any]]] = {}
    for i, tag in enumerate(body.user_tags):
        asset = assets.get(tag.asset_id)
        name = rules.normalize_username(tag.username)
        if asset is None or tag.asset_id not in body.asset_ids or asset.resource_type != "image":
            errors.append(FieldError(f"user_tags.{i}", "Tag a photo that is in this post."))
        elif name is None:
            errors.append(
                FieldError(f"user_tags.{i}", f"{tag.username} is not a valid Instagram username.")
            )
        else:
            tags.setdefault(tag.asset_id, []).append({"username": name, "x": tag.x, "y": tag.y})
    for asset_id, rows in tags.items():
        if len(rows) > USER_TAGS_MAX_PER_IMAGE:
            at = body.asset_ids.index(asset_id)
            errors.append(
                FieldError(
                    f"asset_ids.{at}",
                    f"Tag at most {USER_TAGS_MAX_PER_IMAGE} accounts in one photo.",
                )
            )
    audio = (body.audio_name or "").strip() or None
    if audio is not None and len(audio) > REEL_AUDIO_NAME_MAX_CHARS:
        errors.append(
            FieldError(
                "audio_name", f"Keep the audio name to {REEL_AUDIO_NAME_MAX_CHARS} characters."
            )
        )
    if errors:
        raise ApiError("validation_error", errors=errors)
    return names, location, tags, audio


async def _check_body(session: AsyncSession, body: ScheduledPostDraft) -> _Checked:
    """Accounts are this workspace's and appear once; assets are its post uploads (images and
    videos) and appear once. Every problem is reported at once."""
    errors: list[FieldError] = []
    accounts = await repo.accounts_by_id(session, [t.social_account_id for t in body.targets])
    seen_accounts: set[uuid.UUID] = set()
    for i, target in enumerate(body.targets):
        if target.social_account_id not in accounts:
            errors.append(FieldError(f"targets.{i}", "Account not found."))
        elif target.social_account_id in seen_accounts:
            errors.append(FieldError(f"targets.{i}", "This account is already selected."))
        elif (
            target.options is not None and accounts[target.social_account_id].platform != "youtube"
        ):
            errors.append(
                FieldError(f"targets.{i}.options", "Only a YouTube channel takes these options.")
            )
        seen_accounts.add(target.social_account_id)
    thumbnails = {
        i: t.options.thumbnail_media_id
        for i, t in enumerate(body.targets)
        if t.options is not None and t.options.thumbnail_media_id is not None
    }
    images = await repo.assets_by_id(session, list(thumbnails.values()))
    for i, image_id in thumbnails.items():
        problem = rules.youtube_thumbnail_problem(images.get(image_id))
        if problem:
            errors.append(FieldError(f"targets.{i}.options.thumbnail_media_id", problem))
    found = await repo.assets_by_id(session, body.asset_ids)
    seen_assets: set[uuid.UUID] = set()
    for i, asset_id in enumerate(body.asset_ids):
        asset = found.get(asset_id)
        if asset is None:
            errors.append(FieldError(f"asset_ids.{i}", "This file wasn't found. Upload it again."))
        elif asset.purpose != AssetPurpose.POST or asset.resource_type not in ("image", "video"):
            errors.append(FieldError(f"asset_ids.{i}", "This file wasn't uploaded for a post."))
        elif asset_id in seen_assets:
            errors.append(FieldError(f"asset_ids.{i}", "This file is already in the post."))
        seen_assets.add(asset_id)
    cover = None
    if body.cover_asset_id is not None:
        cover = (await repo.assets_by_id(session, [body.cover_asset_id])).get(body.cover_asset_id)
        if cover is None or cover.purpose != AssetPurpose.POST or cover.resource_type != "image":
            errors.append(FieldError("cover_asset_id", "Use an uploaded image for the cover."))
        elif body.cover_asset_id in seen_assets:
            errors.append(FieldError("cover_asset_id", "The cover can not also be in the post."))
    if errors:
        raise ApiError("validation_error", errors=errors)
    names, location, tags, audio = _check_extras(body, found)
    return _Checked(
        accounts, [found[a] for a in body.asset_ids], names, location, tags, cover, audio
    )


def _reset(target: ScheduledPostTarget) -> None:
    """A failed or canceled target, pending again (Edit and retry)."""
    target.status = TargetStatus.PENDING
    target.claimed_at = None
    target.attempts = 0
    target.poll_count = 0
    target.container_id = None
    target.child_container_ids = []
    target.platform_media_id = None
    target.permalink = None
    target.published_at = None
    target.error_code = None
    target.error_message = None
    target.first_comment_platform_id = None
    target.first_comment_error = None
    target.collaborator_statuses = []
    target.collaborators_checked_at = None
    target.upload_expires_at = None
    target.sent_metadata = None


def _drop_upload(
    session: AsyncSession, target: ScheduledPostTarget, *, deleting: bool = False
) -> None:
    """A pending YouTube target's direct upload ends: its video is deleted from YouTube after
    the commit (a published one is never touched). ``deleting``: the row goes too, so it is
    left as it is (changing it would make the flush update a deleted row)."""
    if target.status == TargetStatus.PUBLISHED:
        return
    if target.platform_media_id and target.options is not None:
        youtube_direct.queue_sync(session, target, target.platform_media_id)
    if not deleting:
        youtube_direct.clear(target)


async def _write_targets(
    session: AsyncSession,
    post: PostRow,
    targets: Sequence[TargetIn],
    *,
    reset: bool,
    direct: bool = False,
) -> None:
    """The post's targets become the body's: kept accounts keep their row (new caption and
    options), others are removed or added. ``direct``: the post is on YouTube's direct route
    (C-196); otherwise a pending target's direct upload is dropped."""
    existing = {t.social_account_id: t for t, _ in await repo.targets_for(session, [post.id])}
    wanted = {t.social_account_id: t for t in targets}
    for account, row in existing.items():
        if account not in wanted:
            _drop_upload(session, row, deleting=True)
    await repo.delete_targets(
        session, [row.id for account, row in existing.items() if account not in wanted]
    )
    for account_id, target in wanted.items():
        override = target.caption_override or None
        options = target.options.model_dump(mode="json") if target.options else None
        current = existing.get(account_id)
        if current is None:
            session.add(
                ScheduledPostTarget(
                    scheduled_post_id=post.id,
                    social_account_id=account_id,
                    caption_override=override,
                    options=options,
                    status=TargetStatus.PENDING,
                )
            )
            continue
        current.caption_override = override
        current.options = options
        if reset and current.status != TargetStatus.PENDING:
            _drop_upload(session, current)
            _reset(current)
        elif (
            not direct
            and current.status == TargetStatus.PENDING
            and (current.platform_media_id or current.upload_expires_at)
        ):
            _drop_upload(session, current)
    await session.flush()


async def _write(
    session: AsyncSession,
    post: PostRow,
    body: ScheduledPostDraft,
    checked: _Checked,
    *,
    now: datetime,
    reset: bool = False,
) -> None:
    post.caption = body.caption
    post.first_comment = body.first_comment or None
    post.publish_at = utc(body.publish_at) if body.publish_at else None
    # No media but text, and only Facebook Pages: a text post (GR-30).
    pages_only = bool(body.targets) and all(
        checked.accounts[t.social_account_id].platform == "facebook" for t in body.targets
    )
    # Only YouTube channels and an empty tray: the video goes straight to YouTube (C-196).
    direct = (
        bool(body.targets)
        and not checked.assets
        and all(checked.accounts[t.social_account_id].platform == "youtube" for t in body.targets)
    )
    post.kind = body.kind
    post.format = (
        PostFormat.REEL
        if direct and body.kind != "story"
        else rules.derive_format(
            [a.resource_type for a in checked.assets],
            story=body.kind == "story",
            text=pages_only and bool(body.caption.strip()) and body.kind != "reel",
            reel=body.kind == "reel",
        )
    )
    post.updated_at = now
    post.collaborators = checked.collaborators
    post.location_id = checked.location_id
    post.cover_asset_id = checked.cover.id if checked.cover else None
    post.cover_offset_ms = body.cover_offset_ms
    post.share_to_feed = body.share_to_feed
    post.audio_name = checked.audio_name
    current = [
        (row.media_asset_id, row.user_tags) for row, _ in await repo.assets_for(session, [post.id])
    ]
    wanted = [(a, checked.tags.get(a, [])) for a in body.asset_ids]
    if current != wanted:
        await repo.replace_assets(session, post.id, body.asset_ids, checked.tags)
    await _write_targets(session, post, body.targets, reset=reset, direct=direct)


async def create(
    session: AsyncSession, body: ScheduledPostDraft, env: Env, *, user_id: uuid.UUID
) -> ScheduledPost:
    """F-13 New post: a draft, empty or pre-filled (a calendar click sends ``publish_at``)."""
    checked = await _check_body(session, body)
    post = PostRow(status=P.DRAFT, caption="", created_by_user_id=user_id)
    session.add(post)
    await session.flush()
    await _write(session, post, body, checked, now=env.now)
    return await _changed(session, post, env)


async def replace(
    session: AsyncSession, scheduled_post_id: uuid.UUID, body: ScheduledPostDraft, env: Env
) -> ScheduledPost:
    """PUT: autosave a draft; Update schedule (a scheduled post must still pass the checklist at
    its time, which must be set and at least 1 minute away); Edit and retry (a failed or
    canceled post becomes a draft, its targets pending)."""
    post = await _locked(session, scheduled_post_id)
    _require_changeable(post, env, (*EDITABLE, *RETRYABLE, P.PENDING_APPROVAL))
    checked = await _check_body(session, body)
    # Update schedule, or a waiting post edited (it keeps waiting, GR-48): checked before anything
    # is written.
    if post.status in (P.SCHEDULED, P.PENDING_APPROVAL):
        kept = {t.social_account_id: t for t, _ in await repo.targets_for(session, [post.id])}
        draft = views.Draft(
            post_id=post.id,
            caption=body.caption,
            first_comment=body.first_comment or None,
            publish_at=utc(body.publish_at) if body.publish_at else None,
            targets=[
                (checked.accounts[t.social_account_id], t.caption_override or None)
                for t in body.targets
            ],
            assets=checked.assets,
            story=body.kind == "story",
            reel=body.kind == "reel",
            collaborators=checked.collaborators,
            location_id=checked.location_id,
            tag_counts=[len(checked.tags.get(a.id, [])) for a in checked.assets],
            cover=checked.cover,
            cover_offset_ms=body.cover_offset_ms,
            share_to_feed=body.share_to_feed,
            audio_name=checked.audio_name,
            options=[
                t.options.model_dump(mode="json") if t.options else None for t in body.targets
            ],
            uploaded=[
                bool(
                    not checked.assets
                    and (row := kept.get(t.social_account_id)) is not None
                    and row.platform_media_id
                )
                for t in body.targets
            ],
        )
        await _require_ready(session, draft, env)
    retry = post.status in RETRYABLE
    if retry:  # a draft may lack a time or media (the schedulable check)
        post.status = P.DRAFT
        post.published_at = None
    await _write(session, post, body, checked, now=env.now, reset=retry)
    return await _changed(session, post, env)


async def _require_ready(
    session: AsyncSession, draft: views.Draft, env: Env, *, check_time: bool = True
) -> None:
    """422 with every failing checklist item, checked at the draft's time; a missing time is a
    failure too."""
    items = await views.check(session, draft, deps=env.deps, now=env.now, check_time=check_time)
    if env.needs_approval and env.prepared_by:
        items = [i for i in items if not (i.field or "").endswith(".options.answers")]
    errors = rules.field_errors(items)
    if check_time and draft.publish_at is None:
        errors.append(FieldError("publish_at", NO_TIME))
    if errors:
        raise ApiError("validation_error", errors=errors)


async def refresh_collaborators(
    session: AsyncSession, scheduled_post_id: uuid.UUID, env: Env
) -> ScheduledPost:
    """Read the collaborators' invite status from Instagram now (FR-PUB-07). A read that fails
    leaves the last answer, so the post comes back as it was."""
    post = await _locked(session, scheduled_post_id)
    if post.status not in PUBLISHED:
        raise _conflict(post.status)
    if await collaborators.refresh_post(session, post, env.deps, env.now):
        return await _changed(session, post, env)
    return await views.post_out(session, post, deps=env.deps, now=env.now)


# ---------------------------------------------------------------- lifecycle


async def _count(session: AsyncSession, post: PostRow, now: datetime) -> None:
    """scheduled_posts_monthly (§1.7): a post counts once per billing period (C-043), so
    unscheduling and scheduling again in the same period costs nothing. 402 quota_exceeded
    when the period's posts are used up."""
    metric = UsageMetric.SCHEDULED_POSTS
    limit = entitlement(await current_plan(session), "scheduled_posts_monthly")
    start, _ = await usage.ensure_counter(session, today=now.date(), limit=limit, metric=metric)
    if post.counted_at is not None and post.counted_at >= datetime.combine(
        start, time(0), tzinfo=UTC
    ):
        return
    if await usage.reserve(session, period_start=start, cost=1, metric=metric) is None:
        row = await usage.counter(session, start, metric=metric)
        allowed = row.limit if row is not None and row.limit is not None else limit
        raise quota_error(
            "scheduled_posts_monthly",
            allowed,
            f"Your plan includes {allowed} scheduled posts a month.",
        )
    post.counted_at = now


async def _ready_at(
    session: AsyncSession, post: PostRow, at: datetime, env: Env, *, check_time: bool
) -> None:
    [loaded] = await views.load(session, [post])
    draft = dataclasses.replace(views.Draft.of(loaded), publish_at=at)
    await _require_ready(session, draft, env, check_time=check_time)


async def _schedule(
    session: AsyncSession, post: PostRow, at: datetime, env: Env, *, check_time: bool = True
) -> None:
    """Schedule at ``at``, or, for a member whose posts need approval, wait for it (GR-48)."""
    await _ready_at(session, post, at, env, check_time=check_time)
    if env.needs_approval:
        await _submit(session, post, at, env)
        return
    await _count(session, post, env.now)  # a waiting post counts when it is approved
    post.publish_at = at
    post.status = P.SCHEDULED
    post.updated_at = env.now


async def _submit(session: AsyncSession, post: PostRow, at: datetime, env: Env) -> None:
    """GR-48: the post waits for approval at ``at``; owners and admins are told when it starts
    waiting (a new time for a waiting post tells nobody again). A sent-back note is done with."""
    started = post.status != P.PENDING_APPROVAL
    post.publish_at = at
    post.status = P.PENDING_APPROVAL
    post.review_note = None
    post.updated_at = env.now
    if started:
        who = await _name(session, post.created_by_user_id)
        await notifications.notify_admins(
            session,
            type=NotificationType.POST_AWAITING_APPROVAL.value,
            severity=Severity.INFO.value,
            title=f"{_what(post).capitalize()} is waiting for approval",
            body=f"{env.prepared_by} prepared it for {who}. Check it, then approve it or send it "
            "back."
            if env.prepared_by
            else f"{who} sent it for approval. Approve it or send it back.",
            link=f"/schedule/{post.id}",
        )


async def _name(session: AsyncSession, user_id: uuid.UUID | None) -> str:
    user = await session.get(User, user_id) if user_id else None
    return (user.name or user.email) if user is not None else "A team member"


def _what(post: PostRow) -> str:
    """ "a reel", "a post": the post's format in words, for notifications."""
    what = rules.format_label(PostFormat(post.format), 2).lower() if post.format else "post"
    what = "carousel" if what.startswith("carousel") else what
    return f"{'an' if what[0] in 'aeiou' else 'a'} {what}"


async def schedule(
    session: AsyncSession, scheduled_post_id: uuid.UUID, publish_at: datetime, env: Env
) -> ScheduledPost:
    """F-13 Schedule (also a draft dropped on the calendar, and a scheduled post's new time).
    A member whose posts need approval sends it for approval instead (GR-48)."""
    post = await _locked(session, scheduled_post_id)
    _require_changeable(post, env)
    await _schedule(session, post, utc(publish_at), env)
    return await _changed(session, post, env)


async def queue(session: AsyncSession, scheduled_post_id: uuid.UUID, env: Env) -> ScheduledPost:
    """Add to queue (FR-PUB-09): the earliest free posting time shared by the post's accounts,
    then as Schedule."""
    post = await _locked(session, scheduled_post_id)
    _require_changeable(post, env)
    [loaded] = await views.load(session, [post])
    at = await slots.queue_time(
        session,
        [account for _, account in loaded.targets],
        timezone=env.timezone,
        now=env.now,
        post_id=post.id,
    )
    await _schedule(session, post, at, env)
    return await _changed(session, post, env)


@dataclass(frozen=True)
class HandOver:
    """Targets to give the publishing jobs once the change is committed."""

    workspace_id: uuid.UUID
    target_ids: list[uuid.UUID]


async def publish_now(
    session: AsyncSession, scheduled_post_id: uuid.UUID, env: Env
) -> tuple[ScheduledPost, HandOver]:
    """F-13 Publish now: Schedule's checks without the 5-minute rule and ``publish_at`` = now.
    The caller commits, then calls ``hand_over``. A member whose posts need approval sends it
    for approval at this moment instead, and nothing is handed over (GR-48)."""
    post = await _locked(session, scheduled_post_id)
    _require_changeable(post, env)
    await _schedule(session, post, env.now, env, check_time=False)
    out = await _changed(session, post, env)
    if post.status == P.PENDING_APPROVAL:
        return out, HandOver(post.workspace_id, [])
    pending = [
        t.id
        for t, _ in await repo.targets_for(session, [post.id])
        if t.status == TargetStatus.PENDING
    ]
    return out, HandOver(post.workspace_id, pending)


async def schedule_uploaded(
    session: AsyncSession, post: PostRow, env: Env, *, now: bool
) -> tuple[ScheduledPost, HandOver | None]:
    """A direct YouTube upload finished (C-196, the post locked by the caller): a "now" post is
    published as Publish now does (the caller hands the targets over after its commit); a draft
    is scheduled at its time; a scheduled post keeps its time."""
    if now:
        await _schedule(session, post, env.now, env, check_time=False)
        out = await _changed(session, post, env)
        pending = [
            t.id
            for t, _ in await repo.targets_for(session, [post.id])
            if t.status == TargetStatus.PENDING
        ]
        return out, HandOver(post.workspace_id, pending)
    if post.status == P.DRAFT and post.publish_at is not None:
        await _schedule(session, post, post.publish_at, env)
    post.updated_at = env.now
    return await _changed(session, post, env), None


async def hand_over(handover: HandOver) -> int:
    """Enqueue ``publish_target`` (T7.3) for each pending target, by name, under the job
    catalogue's ``pub:{target_id}``; publish_target claims a pending target of a due post itself.
    A failed enqueue is logged: the post is due, so the 30-second dispatcher claims its pending
    targets on its next run. Returns how many were queued."""
    from socialhood.jobs.app import INTERACTIVE
    from socialhood.jobs.enqueue import enqueue_named

    queued = 0
    for target_id in handover.target_ids:
        try:
            queued += await enqueue_named(
                "publish_target",
                lane=INTERACTIVE,
                key=f"pub:{target_id}",
                target_id=str(target_id),
                workspace_id=str(handover.workspace_id),
            )
        except Exception:
            log.warning("publish_enqueue_failed", target_id=str(target_id))
    return queued


async def unschedule(
    session: AsyncSession, scheduled_post_id: uuid.UUID, env: Env
) -> ScheduledPost:
    """Back to draft, keeping its time (FR-PUB-04); a draft is returned as it is. A post waiting
    for approval goes back to draft too (GR-48)."""
    post = await _locked(session, scheduled_post_id)
    if post.status == P.DRAFT:
        return await views.post_out(session, post, deps=env.deps, now=env.now)
    _require_changeable(post, env, (P.SCHEDULED, P.PENDING_APPROVAL))
    post.status = P.DRAFT
    post.updated_at = env.now
    return await _changed(session, post, env)


def _check_move(at: datetime, now: datetime) -> None:
    if at < now + MIN_SCHEDULE_LEAD:
        raise ApiError("validation_error", errors=[FieldError("publish_at", rules.TIME_TOO_SOON)])


async def reschedule(
    session: AsyncSession, scheduled_post_id: uuid.UUID, publish_at: datetime, env: Env
) -> ScheduledPost:
    """A calendar move or "Move to…" (FR-PUB-08): a scheduled post to a time at least 1 minute
    away. Drafts are scheduled with Schedule (409)."""
    post = await _locked(session, scheduled_post_id)
    if post.status != P.SCHEDULED:
        raise _conflict(post.status, draft=DRAFT_NOT_MOVED)
    at = utc(publish_at)
    _check_move(at, env.now)
    post.publish_at = at
    post.updated_at = env.now
    return await _changed(session, post, env)


# ---------------------------------------------------------------- approval (GR-48)


async def _waiting(session: AsyncSession, scheduled_post_id: uuid.UUID) -> PostRow:
    post = await _locked(session, scheduled_post_id)
    if post.status != P.PENDING_APPROVAL:
        raise ApiError("conflict", NOT_WAITING)
    return post


async def _tell_author(
    session: AsyncSession, post: PostRow, reviewer: uuid.UUID, *, title: str, body: str, type: str
) -> None:
    if post.created_by_user_id is None or post.created_by_user_id == reviewer:
        return
    await notifications.notify_user(
        session,
        post.created_by_user_id,
        type=type,
        severity=Severity.INFO.value,
        title=title,
        body=body,
        link=f"/schedule/{post.id}",
    )


async def approve(
    session: AsyncSession,
    scheduled_post_id: uuid.UUID,
    env: Env,
    *,
    user_id: uuid.UUID,
    publish_at: datetime | None = None,
    now: bool = False,
    answers: dict[str, bool] | None = None,
) -> tuple[ScheduledPost, HandOver | None]:
    """An owner or admin approves a waiting post: scheduled as Schedule does (the checklist, the
    monthly count) at its own time, at ``publish_at``, or published now (the caller commits, then
    hands the targets over). Its own time, once passed, is 409 conflict asking for a new one.
    ``answers``: the two YouTube questions, for the channels that have not answered (C-247)."""
    post = await _waiting(session, scheduled_post_id)
    for target, _ in await repo.targets_for(session, [post.id]) if answers else []:
        if target.options is not None:
            # A new dict: a change inside a JSON column isn't noticed.
            target.options = {
                **target.options,
                **{k: v for k, v in (answers or {}).items() if target.options.get(k) is None},
            }
    env = dataclasses.replace(env, needs_approval=False)
    if now:
        await _schedule(session, post, env.now, env, check_time=False)
    else:
        at = utc(publish_at) if publish_at is not None else post.publish_at
        assert at is not None  # the schedulable check
        if publish_at is None and at < env.now + MIN_SCHEDULE_LEAD:
            raise ApiError("conflict", TIME_PASSED)
        await _schedule(session, post, at, env)
    post.review_note = None
    post.reviewed_at = env.now
    post.reviewed_by_user_id = user_id
    out = await _changed(session, post, env)
    who = await _name(session, user_id)
    await _tell_author(
        session,
        post,
        user_id,
        type=NotificationType.POST_APPROVED.value,
        title=f"{who} approved your post",
        body="It is publishing now." if now else "It will publish at its scheduled time.",
    )
    if not now:
        return out, None
    pending = [
        t.id
        for t, _ in await repo.targets_for(session, [post.id])
        if t.status == TargetStatus.PENDING
    ]
    return out, HandOver(post.workspace_id, pending)


async def send_back(
    session: AsyncSession,
    scheduled_post_id: uuid.UUID,
    env: Env,
    *,
    user_id: uuid.UUID,
    note: str | None,
) -> ScheduledPost:
    """An owner or admin sends a waiting post back: a draft again, keeping its time, with an
    optional note its author sees on the draft."""
    post = await _waiting(session, scheduled_post_id)
    post.status = P.DRAFT
    post.review_note = (note or "").strip() or None
    post.reviewed_at = env.now
    post.reviewed_by_user_id = user_id
    post.updated_at = env.now
    out = await _changed(session, post, env)
    who = await _name(session, user_id)
    await _tell_author(
        session,
        post,
        user_id,
        type=NotificationType.POST_SENT_BACK.value,
        title=f"{who} sent your post back",
        body=post.review_note or "It is a draft again. Make changes and send it for approval.",
    )
    return out


async def duplicate(
    session: AsyncSession, scheduled_post_id: uuid.UUID, env: Env, *, user_id: uuid.UUID
) -> ScheduledPost:
    """FR-PUB-14: a new draft with the same accounts, captions, media and first comment, without
    a time or automations."""
    source = await repo.get(session, scheduled_post_id)
    if source is None:
        raise ApiError("not_found")
    [loaded] = await views.load(session, [source])
    copy = PostRow(
        status=P.DRAFT,
        format=source.format,
        kind=source.kind,
        caption=source.caption,
        first_comment=source.first_comment,
        collaborators=list(source.collaborators or []),
        location_id=source.location_id,
        cover_asset_id=source.cover_asset_id,
        cover_offset_ms=source.cover_offset_ms,
        share_to_feed=source.share_to_feed,
        audio_name=source.audio_name,
        created_by_user_id=user_id,
    )
    session.add(copy)
    await session.flush()
    session.add_all(
        ScheduledPostAsset(
            scheduled_post_id=copy.id,
            media_asset_id=asset.id,
            position=row.position,
            user_tags=row.user_tags,
        )
        for row, asset in loaded.assets
    )
    session.add_all(
        ScheduledPostTarget(
            scheduled_post_id=copy.id,
            social_account_id=target.social_account_id,
            caption_override=target.caption_override,
            options=target.options,  # a YouTube channel's choices, without its video
            status=TargetStatus.PENDING,
        )
        for target, _ in loaded.targets
    )
    return await _changed(session, copy, env)


async def delete(
    session: AsyncSession, scheduled_post_id: uuid.UUID, *, needs_approval: bool = False
) -> None:
    """Any status but publishing (409). A published post stays on Instagram and in Posts, and
    automations already answering its comments keep it (C-043). A member whose posts need
    approval deletes only drafts and waiting posts (403, GR-48)."""
    post = await _locked(session, scheduled_post_id)
    if post.status == P.PUBLISHING:
        raise ApiError("conflict", rules.PUBLISHING_STARTED)
    if needs_approval and post.status not in SUBMITTABLE:
        raise ApiError("forbidden", APPROVERS_ONLY)
    await _delete(session, post)


async def _delete(session: AsyncSession, post: PostRow) -> None:
    for target, _ in await repo.targets_for(session, [post.id]):
        # a direct upload waiting on YouTube goes too (C-196)
        _drop_upload(session, target, deleting=True)
    await repo.keep_published_links(session, post.id)
    await repo.delete_posts(session, [post.id])


# ---------------------------------------------------------------- bulk (FR-PUB-14)


def _skip(post: PostRow, code: str, message: str) -> BulkSkipped:
    return BulkSkipped(id=post.id, code=code, message=message)


def _conflict_skip(post: PostRow) -> BulkSkipped:
    error = _conflict(post.status)
    return _skip(post, error.code, error.detail or "")


async def bulk(
    session: AsyncSession, body: BulkScheduledPostRequest, env: Env
) -> BulkScheduledPostResult:
    """Shift, unschedule or delete several posts. An id that isn't this workspace's makes the
    whole request 404; each post the action can't apply to is skipped with the reason."""
    if body.action == "shift" and not body.shift_minutes:
        raise ApiError(
            "validation_error",
            errors=[FieldError("shift_minutes", "Say how many minutes to move the posts.")],
        )
    ids = list(dict.fromkeys(body.ids))
    locked = {p.id: p for p in await repo.lock_many(session, ids)}
    if len(locked) != len(ids):
        raise ApiError("not_found")
    changed: list[PostRow] = []
    untouched: list[PostRow] = []
    deleted: list[uuid.UUID] = []
    skipped: list[BulkSkipped] = []
    for post in (locked[i] for i in ids):
        if body.action == "delete":
            if post.status == P.PUBLISHING:
                skipped.append(_conflict_skip(post))
            else:
                await _delete(session, post)
                deleted.append(post.id)
        elif body.action == "unschedule":
            if post.status == P.DRAFT:
                untouched.append(post)
            elif post.status == P.SCHEDULED:
                post.status = P.DRAFT
                post.updated_at = env.now
                changed.append(post)
            else:
                skipped.append(_conflict_skip(post))
        elif post.status != P.SCHEDULED or post.publish_at is None:
            skipped.append(_conflict_skip(post))
        else:
            at = post.publish_at + timedelta(minutes=body.shift_minutes or 0)
            if at < env.now + MIN_SCHEDULE_LEAD:
                skipped.append(
                    _skip(
                        post,
                        "validation_error",
                        "The new time would be less than 1 minute from now.",
                    )
                )
            else:
                post.publish_at = at
                post.updated_at = env.now
                changed.append(post)
    await _reload(session, changed)
    if changed:
        await youtube_direct.queue_changed(session, [p.id for p in changed])
        await views.publish_updated(session, changed, deps=env.deps, now=env.now)
    by_id = {p.id: p for p in changed + untouched}
    return BulkScheduledPostResult(
        updated=await views.summaries(session, [by_id[i] for i in ids if i in by_id]),
        deleted_ids=deleted,
        skipped=skipped,
    )
