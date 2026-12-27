"""Posts (§2.15): the synced posts list for the automation post picker (T4.3, UX-SCR-03) and the
Comments grid (FR-CMT-03), post detail with its summary and topics, and a post's comments
(FR-CMT-04, UX-SCR-05). The list query is in services/automations/queries.py; post detail, the
comment list and the summary refresh are in services/comments/ (T6.3). Any member. Another
workspace's post is 404 not_found.
"""

from __future__ import annotations

import uuid
from datetime import UTC, datetime
from typing import Annotated

from fastapi import APIRouter, Query, Request, Response

from socialhood.api import ratelimit
from socialhood.auth.deps import AnyMember, CanManagePublishing, CanReply, Session
from socialhood.billing.entitlements import credits_gate
from socialhood.platforms.deps import deps_from
from socialhood.realtime.events import commit_and_publish
from socialhood.schemas.posts import (
    CommentFilter,
    CommentList,
    PostDetail,
    PostList,
    PostSort,
    PostText,
    PostTextUpdate,
)
from socialhood.services.automations import queries
from socialhood.services.comments import backfill, edit_post, summaries
from socialhood.services.comments import queries as comment_queries

router = APIRouter(prefix="/v1/w/{wid}", tags=["posts"])


@router.get("/posts", operation_id="list_posts")
async def list_posts(
    ctx: AnyMember,
    session: Session,
    account_id: Annotated[uuid.UUID | None, Query()] = None,
    q: Annotated[str | None, Query(max_length=100)] = None,
    cursor: Annotated[str | None, Query(max_length=200)] = None,
    limit: Annotated[int, Query(ge=1, le=60)] = 24,
    sort: Annotated[PostSort, Query()] = "recent",
) -> PostList:
    """Newest first; ``q`` searches captions. Stories are left out (they take no comments).
    Each post carries its comment counts and sentiment split (``stats``, FR-CMT-03) and its
    ``needs_reply_count`` (D-11). ``sort=needs_reply`` puts the posts with the most comments
    waiting for a reply first (newest first among equals); its cursor is opaque like the other."""
    return await queries.list_posts(
        session,
        account_id=account_id,
        q=q,
        cursor=cursor,
        limit=limit,
        sort=sort,
        now=datetime.now(UTC),
    )


@router.get("/posts/{post_id}", operation_id="get_post")
async def get_post(post_id: uuid.UUID, ctx: AnyMember, session: Session) -> PostDetail:
    """FR-CMT-04: the post with its counts, sentiment split, summary and topics (at most 6,
    largest first). post.updated carries the same shape when any of them change."""
    detail = await comment_queries.get_post(session, post_id, now=datetime.now(UTC))
    item = await comment_queries.post_or_404(session, post_id)
    detail.editable = await edit_post.editable(session, item)
    return detail


@router.get("/posts/{post_id}/text", operation_id="get_post_text")
async def get_post_text(
    request: Request, post_id: uuid.UUID, ctx: CanManagePublishing, session: Session
) -> PostText:
    """A published post's text to edit (C-243), YouTube's read from YouTube. 409
    capability_unavailable when the platform doesn't let us change this post."""
    state = request.app.state
    return await edit_post.read(
        session, state.redis, deps_from(state.http, state.settings), post_id
    )


@router.put(
    "/posts/{post_id}/text", operation_id="update_post_text", dependencies=[ratelimit.SENDS]
)
async def update_post_text(
    request: Request,
    post_id: uuid.UUID,
    body: PostTextUpdate,
    ctx: CanManagePublishing,
    session: Session,
) -> PostDetail:
    """Change a published post's text on its platform (C-243): a YouTube video's title and
    description, or the text of a Facebook post Amplychat published. Refusals as for a comment
    reply."""
    state = request.app.state
    await edit_post.edit(session, state.redis, deps_from(state.http, state.settings), post_id, body)
    await commit_and_publish(session, state.redis)
    return await get_post(post_id, ctx, session)


@router.post(
    "/posts/{post_id}/summary",
    status_code=202,
    operation_id="refresh_post_summary",
    dependencies=[ratelimit.AI],
)
async def refresh_post_summary(post_id: uuid.UUID, ctx: CanReply, session: Session) -> Response:
    """The summary card's Refresh (UX-SCR-05): queue summarize_post now (TR-AI-11); post.updated
    carries the new summary and topics. 402 quota_exceeded (ai_credits_monthly, with the plan's
    limit) without AI credits; 409 when the post has no analysed comments yet, or AI analysis is
    off for its account."""
    item = await comment_queries.post_or_404(session, post_id)
    async with credits_gate(session):  # §2.15 credits: the 402 names the plan's limit
        await summaries.request_summary(session, item)
    return Response(status_code=202)


@router.get("/posts/{post_id}/comments", operation_id="list_post_comments")
async def list_post_comments(
    post_id: uuid.UUID,
    ctx: AnyMember,
    session: Session,
    comment_filter: Annotated[CommentFilter, Query(alias="filter")] = "all",
    cursor: Annotated[str | None, Query(max_length=200)] = None,
    limit: Annotated[int, Query(ge=1, le=100)] = 30,
) -> CommentList:
    """The post's comments, newest first, narrowed by one filter chip (UX-SCR-05; the filters are
    defined with ``CommentFilter`` in schemas/posts.py; ``needs_reply`` is the nav badge's rule,
    D-11; ``important``: unanswered questions, buying, negative or 10+ likes). Deleted comments are
    left out."""
    return await comment_queries.list_comments(
        session,
        post_id,
        comment_filter=comment_filter,
        cursor=cursor,
        limit=limit,
        now=datetime.now(UTC),
    )


@router.post(
    "/posts/{post_id}/comments/fetch",
    status_code=204,
    operation_id="fetch_post_comments",
    dependencies=[ratelimit.COMMENT_FETCH],
)
async def fetch_post_comments(
    request: Request, post_id: uuid.UUID, ctx: AnyMember, session: Session
) -> Response:
    """The post was opened (C-245): read its comments from the platform now and store the new ones,
    ready for ``list_post_comments``. Refusals as for a comment reply."""
    state = request.app.state
    await backfill.fetch_post(session, state.redis, deps_from(state.http, state.settings), post_id)
    await commit_and_publish(session, state.redis)
    return Response(status_code=204)
