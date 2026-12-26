"""C-243: editing a published post's text. A YouTube video's title and description change on YouTube
first, then here; a Facebook post only when Amplychat published it; Instagram never."""

from __future__ import annotations

import uuid
from collections.abc import AsyncIterator
from datetime import UTC, datetime, timedelta
from typing import Any

import httpx
import pytest
from redis.asyncio import Redis
from sqlalchemy.ext.asyncio import AsyncEngine

from socialhood.db.tenancy import workspace_scope
from socialhood.errors import ApiError
from socialhood.models.connections import SocialAccount
from socialhood.models.media import MediaItem
from socialhood.models.publishing import ScheduledPost, ScheduledPostTarget
from socialhood.platforms.buckets import YouTubeQuota
from socialhood.platforms.youtube.fake import CHANNEL, FakeYouTube
from socialhood.platforms.youtube.publishing import Video
from socialhood.realtime.events import commit_and_publish
from socialhood.schemas.posts import PostText, PostTextUpdate
from socialhood.services.comments import edit_post
from socialhood.settings import Settings
from tests.support.api import Clerk, sign_in
from tests.support.ingest import stream
from tests.support.runtime import World, make_world, platform_deps
from tests.support.youtube import make_channel

VIDEO = "vidBread01"


@pytest.fixture
async def world(
    engine: AsyncEngine,
    redis: Redis,
    api_settings: Settings,
    monkeypatch: pytest.MonkeyPatch,
    fake_youtube: FakeYouTube,
    clean_db: None,
    queue: None,
) -> AsyncIterator[World]:
    stale = [key async for key in redis.scan_iter("bucket:youtube_units:*")]
    if stale:
        await redis.delete(*stale)
    fake_youtube.videos[VIDEO] = Video(
        id=VIDEO,
        channel_id=CHANNEL.id,
        title="Sourdough in 60 seconds",
        description="How we fold the dough",
        privacy="public",
        upload_status="processed",
        processing="succeeded",
        published_at=datetime.now(UTC) - timedelta(days=2),
    )
    async with platform_deps(api_settings, monkeypatch) as deps:
        yield await make_world(engine, redis, deps)


async def add_post(world: World, account_id: uuid.UUID, ref: str, kind: str = "image") -> uuid.UUID:
    with workspace_scope(world.wid):
        async with world.maker() as session:
            item = MediaItem(
                social_account_id=account_id,
                platform_media_id=ref,
                media_type=kind,
                caption="Old text",
                posted_at=datetime.now(UTC),
            )
            session.add(item)
            await session.commit()
            return item.id


async def video_post(world: World, engine: AsyncEngine) -> uuid.UUID:
    return await add_post(world, await make_channel(engine, world.wid), VIDEO, "video")


async def edit(world: World, post: uuid.UUID, **body: Any) -> None:
    with workspace_scope(world.wid):
        async with world.maker() as session:
            await edit_post.edit(session, world.redis, world.deps, post, PostTextUpdate(**body))
            await commit_and_publish(session, world.redis)


async def test_a_video_changes_on_youtube_then_here(
    world: World, engine: AsyncEngine, fake_youtube: FakeYouTube
) -> None:
    post = await video_post(world, engine)
    with workspace_scope(world.wid):
        async with world.maker() as session:
            now = await edit_post.read(session, world.redis, world.deps, post)
    assert now == PostText(title="Sourdough in 60 seconds", text="How we fold the dough")

    await edit(world, post, title=" Sourdough, faster ", text="New words")

    video = fake_youtube.videos[VIDEO]
    assert (video.title, video.description) == ("Sourdough, faster", "New words")
    [row] = await world.rows("SELECT caption FROM media_items WHERE id = :id", id=post)
    assert row["caption"] == "New words"
    [(kind, data)] = await stream(world.redis, world.wid)
    assert (kind, data["post"]["caption"]) == ("post.updated", "New words")


@pytest.mark.parametrize(
    ("body", "field"),
    [
        ({"text": "No title"}, "title"),
        ({"title": "a < b", "text": ""}, "title"),
        ({"title": "Fine", "text": "<b>"}, "text"),
        ({"title": "Fine", "text": "é" * 2501}, "text"),  # 5,002 bytes
    ],
)
async def test_youtube_s_limits_are_checked_before_it_is_called(
    world: World,
    engine: AsyncEngine,
    fake_youtube: FakeYouTube,
    body: dict[str, str],
    field: str,
) -> None:
    post = await video_post(world, engine)
    with pytest.raises(ApiError) as refused:
        await edit(world, post, **body)
    assert refused.value.code == "validation_error"
    assert [e.field for e in refused.value.errors or []] == [field]
    assert fake_youtube.named("edit") == []


async def test_an_edit_stops_when_the_day_s_units_are_nearly_used(
    world: World, engine: AsyncEngine, fake_youtube: FakeYouTube
) -> None:
    post = await video_post(world, engine)
    await YouTubeQuota(world.redis).take(9_460, ceiling=10_000, now=datetime.now(UTC))
    with pytest.raises(ApiError) as refused:
        await edit(world, post, title="Fine", text="Fine")
    assert refused.value.code == "rate_limited"
    assert fake_youtube.named("edit") == []


async def test_only_a_page_post_amplychat_published_can_change(world: World) -> None:
    now = datetime.now(UTC)
    with workspace_scope(world.wid):
        async with world.maker() as session:
            accounts = {
                platform: SocialAccount(
                    platform=platform, platform_account_id=f"{platform}1", status="active"
                )
                for platform in ("facebook", "instagram")
            }
            session.add_all(accounts.values())
            await session.flush()
            for ref in ("1_10", "20"):  # a post, and a video of ours
                ours = ScheduledPost(
                    format="image", caption="Old text", status="published", publish_at=now
                )
                session.add(ours)
                await session.flush()
                session.add(
                    ScheduledPostTarget(
                        scheduled_post_id=ours.id,
                        social_account_id=accounts["facebook"].id,
                        status="published",
                        platform_media_id=ref,
                    )
                )
            await session.commit()
            page, insta = accounts["facebook"].id, accounts["instagram"].id
    posts = {
        "ours": await add_post(world, page, "1_10"),
        "made on Facebook": await add_post(world, page, "1_11"),
        "our video": await add_post(world, page, "20", "video"),
        "instagram": await add_post(world, insta, "30_1"),
    }
    with workspace_scope(world.wid):
        async with world.maker() as session:
            found = set()
            for name, post in posts.items():
                item = await session.get(MediaItem, post)
                assert item is not None
                if await edit_post.editable(session, item):
                    found.add(name)
    assert found == {"ours"}
    with pytest.raises(ApiError) as refused:
        await edit(world, posts["instagram"], text="New words")
    assert (refused.value.code, refused.value.detail) == (
        "capability_unavailable",
        edit_post.NOT_EDITABLE,
    )


async def test_the_api_edits_for_admins_only(
    client: httpx.AsyncClient, clerk: Clerk, engine: AsyncEngine, fake_youtube: FakeYouTube
) -> None:
    clerk_id, me = await sign_in(client, clerk, email="owner@example.com", first_name="Asha")
    wid, headers = me["workspaces"][0]["id"], clerk.headers(clerk_id)
    missing = f"/v1/w/{wid}/posts/{uuid.uuid4()}/text"
    assert (await client.get(missing, headers=headers)).status_code == 404
    from sqlalchemy import text

    async with engine.begin() as conn:
        await conn.execute(
            text("UPDATE workspace_members SET role = 'agent' WHERE workspace_id = :w"), {"w": wid}
        )
    assert (await client.get(missing, headers=headers)).status_code == 403
    refused = await client.put(missing, headers=headers, json={"title": "a", "text": "b"})
    assert refused.status_code == 403
