"""YT4: YouTube comments against a fake YouTube. The poll (the first one a backfill, later ones live
and stopping at the first page with nothing new, the channel's own comments skipped, the video
stored from YouTube), people's actions (reply under the thread, hide, unhide refused, delete
falling back to rejecting, the daily units), nothing automatic (no automation, no auto-hide, while
the analysis still runs), and the "important" filter, flag and count."""

from __future__ import annotations

import uuid
from collections.abc import AsyncIterator
from dataclasses import dataclass, replace
from datetime import UTC, datetime, timedelta
from typing import Any

import pytest
from redis.asyncio import Redis
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine

from socialhood.ai.fake import FakeCall, FakeProvider, comment_ids
from socialhood.db.tenancy import workspace_scope
from socialhood.errors import ApiError
from socialhood.jobs.tasks.youtube_comments import dispatch_refreshes
from socialhood.platforms.buckets import (
    YOUTUBE_POLL_CEILING,
    YOUTUBE_QUOTA_REACHED,
    YouTubeQuota,
)
from socialhood.platforms.errors import PlatformError
from socialhood.platforms.youtube.adapter import NOT_RESTORABLE
from socialhood.platforms.youtube.fake import CHANNEL, FakeYouTube
from socialhood.platforms.youtube.publishing import Video
from socialhood.realtime.events import commit_and_publish
from socialhood.services import youtube_comments, youtube_retention
from socialhood.services.automations import runtime
from socialhood.services.automations.queries import list_posts
from socialhood.services.comments import actions, analysis, backfill, queries
from socialhood.services.sync import sync_account_media
from socialhood.settings import Settings
from tests.support.automations import make_automation
from tests.support.comments import reading
from tests.support.ingest import jobs, stream
from tests.support.runtime import World, make_world, platform_deps
from tests.support.youtube import make_channel

VIDEO = "vidBread01"


@dataclass
class Tube:
    world: World
    fake: FakeYouTube
    channel: uuid.UUID

    @property
    def redis(self) -> Redis:
        return self.world.redis

    async def poll(self) -> youtube_comments.PollResult | None:
        return await youtube_comments.poll_account(
            self.world.maker,
            self.redis,
            self.world.deps,
            workspace_id=self.world.wid,
            account_id=self.channel,
        )

    async def rows(self, sql: str, **params: Any) -> list[dict[str, Any]]:
        return await self.world.rows(sql, **params)

    async def comment_id(self, platform_comment_id: str) -> uuid.UUID:
        [row] = await self.rows(
            "SELECT id FROM comments WHERE platform_comment_id = :p", p=platform_comment_id
        )
        return uuid.UUID(str(row["id"]))

    async def act(self, name: str, comment_id: uuid.UUID, **kwargs: Any) -> Any:
        """A person's comment action, as the API runs it."""
        with workspace_scope(self.world.wid):
            async with self.world.maker() as session:
                out = await getattr(actions, name)(
                    session, self.redis, self.world.deps, comment_id, **kwargs
                )
                await commit_and_publish(session, self.redis)
                return out

    async def clear_events(self) -> None:
        await self.redis.delete(f"events:{self.world.wid}")


@pytest.fixture
async def tube(
    engine: AsyncEngine,
    redis: Redis,
    api_settings: Settings,
    monkeypatch: pytest.MonkeyPatch,
    fake_youtube: FakeYouTube,
    clean_db: None,
    queue: None,
) -> AsyncIterator[Tube]:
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
        views=40,
        likes=5,
        comments=4,
    )
    async with platform_deps(api_settings, monkeypatch) as deps:
        world = await make_world(engine, redis, deps)
        yield Tube(world, fake_youtube, await make_channel(engine, world.wid))


def seed(tube: Tube) -> dict[str, str]:
    """Three viewers' threads (one with a reply), and the channel's own reply (skipped)."""
    store = tube.fake.comment_threads
    now = datetime.now(UTC)
    first = store.add(VIDEO, "Lovely crumb", at=now - timedelta(hours=3))
    second = store.add(VIDEO, "What flour is this?", at=now - timedelta(hours=2), likes=14)
    reply = store.add(VIDEO, "Same question!", parent_id=second, author="UCben", name="Ben")
    own = store.add(VIDEO, "Thanks!", parent_id=first, author=CHANNEL.id, name=CHANNEL.title)
    third = store.add(VIDEO, "Too salty for me", at=now - timedelta(hours=1))
    return {"first": first, "second": second, "reply": reply, "own": own, "third": third}


# ---------------------------------------------------------------- the poll


async def test_the_first_poll_is_a_backfill_and_later_polls_stop_early(tube: Tube) -> None:
    ids = seed(tube)
    tube.fake.comment_threads.page_size = 2

    first = await tube.poll()

    assert first == youtube_comments.PollResult(pages=2, stored=4, backfill=True)
    calls = tube.fake.named("comment_threads")
    assert [(c["channel_id"], c["video_id"]) for c in calls] == [(CHANNEL.id, None)] * 2
    stored = {r["platform_comment_id"]: r for r in await tube.rows("SELECT * FROM comments")}
    assert set(stored) == {ids["first"], ids["second"], ids["reply"], ids["third"]}  # not "own"
    assert stored[ids["reply"]]["parent_platform_comment_id"] == ids["second"]
    assert stored[ids["second"]]["like_count"] == 14
    [post] = await tube.rows(
        "SELECT * FROM media_items WHERE social_account_id = :a", a=tube.channel
    )
    assert (post["platform_media_id"], post["media_type"]) == (VIDEO, "video")  # read from YouTube
    assert post["permalink"] == f"https://www.youtube.com/watch?v={VIDEO}"
    assert post["comment_stats"]["total"] == 4
    kinds = [kind for kind, _ in await stream(tube.redis, tube.world.wid)]
    assert "comment.created" not in kinds  # a backfill publishes the post only
    assert "post.updated" in kinds
    assert await jobs("run_automation") == []
    await tube.clear_events()

    # Live: one new thread on the first page; the second page holds nothing new, so it stops.
    tube.fake.comment_threads.add(VIDEO, "Can I order a loaf?")
    second = await tube.poll()
    assert second == youtube_comments.PollResult(pages=2, stored=1, backfill=False)
    kinds = [kind for kind, _ in await stream(tube.redis, tube.world.wid)]
    assert kinds == ["comment.created", "post.updated"]

    # Nothing new: one page.
    third = await tube.poll()
    assert third == youtube_comments.PollResult(pages=1, stored=0, backfill=False)


async def test_replies_made_on_youtube_answer_the_comments_they_name(tube: Tube) -> None:
    """C-233: the channel's replies on YouTube show on the comments and end "needs a reply"."""
    store, now = tube.fake.comment_threads, datetime.now(UTC)
    ago = lambda minutes: now - timedelta(minutes=minutes)  # noqa: E731
    top = store.add(VIDEO, "What flour?", author="UCana", name="@ana", at=ago(60))
    ben = store.add(VIDEO, "Which oven?", author="UCben", name="@ben", parent_id=top, at=ago(50))
    benny = store.add(VIDEO, "How?", author="UCbenny", name="@benny", parent_id=top, at=ago(45))
    await tube.poll()

    async def replies() -> dict[str, str | None]:
        rows = await tube.rows("SELECT platform_comment_id, our_reply_text FROM comments")
        return {r["platform_comment_id"]: r["our_reply_text"] for r in rows}

    channel = {"author": CHANNEL.id, "name": CHANNEL.title}
    store.add(VIDEO, "@ben a gas one", parent_id=top, at=ago(40), **channel)
    await tube.clear_events()
    await tube.poll()
    assert await replies() == {top: None, ben: "@ben a gas one", benny: None}
    kinds = [kind for kind, _ in await stream(tube.redis, tube.world.wid)]
    assert kinds == ["comment.updated", "post.updated"]

    store.add(VIDEO, "Strong white", parent_id=top, at=ago(30), **channel)
    await tube.poll()
    assert await replies() == {top: "Strong white", ben: "@ben a gas one", benny: None}
    # A question asked after the reply still waits.
    later = store.add(VIDEO, "And how much?", author="UCana", name="@ana", parent_id=top)
    await tube.poll()
    assert (await replies())[later] is None


async def test_once_an_hour_the_poll_reads_on_through_the_last_7_days(tube: Tube) -> None:
    store, now = tube.fake.comment_threads, datetime.now(UTC)
    store.page_size = 1
    store.add(VIDEO, "Very old, is it?", at=now - timedelta(days=9))
    old = store.add(VIDEO, "How long to prove?", at=now - timedelta(days=5))
    store.add(VIDEO, "Which tin?", at=now - timedelta(hours=1))
    await tube.poll()  # the backfill
    store.add(VIDEO, "Two hours", parent_id=old, author=CHANNEL.id, name=CHANNEL.title)

    assert await tube.poll() == youtube_comments.PollResult(pages=1, stored=0)
    await tube.redis.delete(f"ytreread:{tube.channel}")  # an hour later
    assert await tube.poll() == youtube_comments.PollResult(pages=3, stored=0)
    [row] = await tube.rows(
        "SELECT our_reply_text FROM comments WHERE platform_comment_id = :p", p=old
    )
    assert row["our_reply_text"] == "Two hours"


async def test_polling_skips_once_the_day_s_units_pass_8000(tube: Tube) -> None:
    seed(tube)
    now = datetime.now(UTC)
    await YouTubeQuota(tube.redis).take(8_000, ceiling=10_000, now=now)

    assert await tube.poll() is None
    assert tube.fake.named("comment_threads") == []


async def test_a_poll_failure_is_logged_and_the_next_poll_tries_again(tube: Tube) -> None:
    seed(tube)
    tube.fake.fail_on("comment_threads", PlatformError("platform_unavailable"))
    assert await tube.poll() == youtube_comments.PollResult(pages=0, stored=0, backfill=True)
    assert (await tube.poll() or youtube_comments.PollResult()).stored == 4


async def test_the_dispatcher_queues_one_poll_per_youtube_channel(tube: Tube) -> None:
    from socialhood.jobs.tasks import youtube_comments as poll_jobs

    assert await poll_jobs.dispatch_polls(tube.world.maker) == 1
    assert await poll_jobs.dispatch_polls(tube.world.maker) == 0  # still waiting: not again

    [job] = await jobs("poll_youtube_comments")
    assert job["queueing_lock"] == f"ytcomments:{tube.channel}"
    assert (job["queue_name"], job["args"]["account_id"]) == ("bulk", str(tube.channel))


# ---------------------------------------------------------------- people's actions


async def test_people_reply_hide_and_delete_youtube_comments(tube: Tube) -> None:
    ids = seed(tube)
    await tube.poll()
    reply_id = await tube.comment_id(ids["reply"])

    out = await tube.act("reply", reply_id, text="It's stoneground rye", now=datetime.now(UTC))

    [call] = tube.fake.named("reply_comment")
    assert call["parent_id"] == ids["second"]  # under the thread's top-level comment
    assert out.public_reply.platform_id.startswith(f"{ids['second']}.")

    second_id = await tube.comment_id(ids["second"])
    hidden = await tube.act("set_hidden", second_id, hidden=True)
    assert hidden.hidden is True
    assert tube.fake.comment_threads.items[ids["second"]].status == "rejected"

    tube.fake.fail_on(
        "moderate_comment", PlatformError("platform_rejected", platform_code="processingFailure")
    )
    with pytest.raises(ApiError) as refused:
        await tube.act("set_hidden", second_id, hidden=False)
    assert (refused.value.code, refused.value.detail) == ("capability_unavailable", NOT_RESTORABLE)

    third_id = await tube.comment_id(ids["third"])
    await tube.act("delete", third_id, now=datetime.now(UTC))
    assert [c["comment_id"] for c in tube.fake.named("delete_comment")] == [ids["third"]]
    assert tube.fake.comment_threads.items[ids["third"]].status == "rejected"  # the fallback
    [row] = await tube.rows("SELECT deleted_at FROM comments WHERE id = :id", id=third_id)
    assert row["deleted_at"] is not None
    # 4 writes of 50 units (the refused unhide counted too: Google counts the call).
    assert await YouTubeQuota(tube.redis).used(datetime.now(UTC)) >= 200


async def test_writes_stop_when_the_day_s_units_are_nearly_used(tube: Tube) -> None:
    ids = seed(tube)
    await tube.poll()
    await YouTubeQuota(tube.redis).take(9_460, ceiling=10_000, now=datetime.now(UTC))

    with pytest.raises(ApiError) as refused:
        await tube.act(
            "reply", await tube.comment_id(ids["third"]), text="Sorry!", now=datetime.now(UTC)
        )

    assert (refused.value.code, refused.value.detail) == ("rate_limited", YOUTUBE_QUOTA_REACHED)
    assert int(refused.value.headers["Retry-After"]) > 0
    assert tube.fake.named("reply_comment") == []


# ---------------------------------------------------------------- nothing automatic


def spam_for(text: str) -> Any:
    def respond(call: FakeCall) -> dict[str, Any]:
        lines = dict(
            line.split(": ", 1)
            for line in call.contents[0].text.splitlines()
            if line[:1].isdigit() and ": " in line
        )
        return {
            "items": [
                reading(n, intent="spam", spam=True)
                if text in lines.get(n, "")
                else reading(n, intent="pricing")
                for n in comment_ids(call)
            ]
        }

    return respond


async def test_no_automation_or_auto_hide_ever_acts_on_a_youtube_comment(
    tube: Tube, fake_ai: FakeProvider
) -> None:
    await make_automation(
        tube.world.engine,
        workspace_id=tube.world.wid,
        account_id=tube.channel,
        trigger="comment_any",
        keywords=(),
        public_reply_texts=["Thanks!"],
    )
    async with tube.world.engine.begin() as conn:
        await conn.execute(
            text("UPDATE social_accounts SET auto_hide_spam = true WHERE id = :id"),
            {"id": tube.channel},
        )
    seed(tube)
    await tube.poll()  # the backfill
    spam = tube.fake.comment_threads.add(VIDEO, "FREE subscribers at my channel")
    await tube.poll()  # live

    spam_id = await tube.comment_id(spam)
    assert await jobs("run_automation") == []
    assert await tube.world.run("comment", spam_id) == runtime.Outcome.IGNORED

    fake_ai.respond("comment_analysis", spam_for("FREE"))
    with workspace_scope(tube.world.wid):
        run = await analysis.analyze_comments(
            tube.world.maker,
            tube.redis,
            tube.world.deps.settings,
            tube.world.deps,
            workspace_id=tube.world.wid,
            account_id=tube.channel,
        )
    assert (run.analysed, run.hidden) == (5, 0)  # analysed, never hidden
    [row] = await tube.rows(
        "SELECT c.hidden, a.is_spam FROM comments c JOIN comment_analyses a ON a.comment_id = c.id"
        " WHERE c.id = :id",
        id=spam_id,
    )
    assert (row["hidden"], row["is_spam"]) == (False, True)
    assert tube.fake.named("moderate_comment") == []
    assert tube.fake.named("reply_comment") == []


# ---------------------------------------------------------------- important (every platform)


async def test_important_comments_are_flagged_filtered_and_counted(
    tube: Tube, fake_ai: FakeProvider
) -> None:
    ids = seed(tube)
    await tube.poll()
    [post] = await tube.rows(
        "SELECT id FROM media_items WHERE social_account_id = :a", a=tube.channel
    )
    post_id = uuid.UUID(str(post["id"]))
    now = datetime.now(UTC)

    async def important() -> set[str]:
        with workspace_scope(tube.world.wid):
            async with tube.world.maker() as session:
                page = await queries.list_comments(
                    session, post_id, comment_filter="important", cursor=None, limit=30, now=now
                )
        assert all(c.important for c in page.items)
        return {c.platform_comment_id for c in page.items}

    # Before analysis: only the 14-like comment.
    assert await important() == {ids["second"]}
    [stats] = await tube.rows("SELECT comment_stats FROM media_items WHERE id = :id", id=post_id)
    assert stats["comment_stats"]["important"] == 1

    def respond(call: FakeCall) -> dict[str, Any]:
        lines = dict(
            line.split(": ", 1)
            for line in call.contents[0].text.splitlines()
            if line[:1].isdigit() and ": " in line
        )
        rules: dict[str, dict[str, Any]] = {
            "salty": {"sentiment": "negative"},
            "Same question": {"intent": "product_inquiry"},
        }
        return {
            "items": [
                reading(n, **next((r for k, r in rules.items() if k in lines.get(n, "")), {}))
                for n in comment_ids(call)
            ]
        }

    fake_ai.respond("comment_analysis", respond)
    with workspace_scope(tube.world.wid):
        await analysis.analyze_comments(
            tube.world.maker,
            tube.redis,
            tube.world.deps.settings,
            tube.world.deps,
            workspace_id=tube.world.wid,
            account_id=tube.channel,
        )
    assert await important() == {ids["second"], ids["reply"], ids["third"]}
    [stats] = await tube.rows("SELECT comment_stats FROM media_items WHERE id = :id", id=post_id)
    assert stats["comment_stats"]["important"] == 3

    # Answered: no longer important, and the post's count follows.
    await tube.act("reply", await tube.comment_id(ids["third"]), text="Sorry!", now=now)
    assert await important() == {ids["second"], ids["reply"]}
    [stats] = await tube.rows("SELECT comment_stats FROM media_items WHERE id = :id", id=post_id)
    assert stats["comment_stats"]["important"] == 2


# ---------------------------------------------------------------- opening a post (C-245)


async def open_post(tube: Tube) -> None:
    [post] = await tube.rows("SELECT id FROM media_items WHERE platform_media_id = :v", v=VIDEO)
    with workspace_scope(tube.world.wid):
        async with tube.world.maker() as session:
            await backfill.fetch_post(session, tube.redis, tube.world.deps, post["id"])
            await commit_and_publish(session, tube.redis)


async def test_opening_a_video_reads_its_comments_at_once(tube: Tube) -> None:
    store, now = tube.fake.comment_threads, datetime.now(UTC)
    first = store.add(VIDEO, "Lovely crumb", at=now - timedelta(hours=3))
    await tube.poll()
    await tube.clear_events()

    old = store.add(VIDEO, "Missed one", at=now - timedelta(hours=2))
    new = store.add(VIDEO, "Can I order a loaf?")
    store.add(VIDEO, "Thanks!", author=CHANNEL.id, name=CHANNEL.title)
    store.add("anotherVid", "Elsewhere")
    await open_post(tube)

    rows = await tube.rows("SELECT platform_comment_id FROM comments")
    assert {r["platform_comment_id"] for r in rows} == {first, old, new}
    [post] = await tube.rows("SELECT comment_stats FROM media_items")
    assert post["comment_stats"]["total"] == 3
    events = await stream(tube.redis, tube.world.wid)
    created = [d["comment"]["text"] for kind, d in events if kind == "comment.created"]
    assert created == ["Can I order a loaf?"]  # the old one is stored quietly
    assert await jobs("run_automation") == []

    calls = len(tube.fake.named("comment_threads"))
    await tube.clear_events()
    await open_post(tube)  # refreshed at once: YouTube isn't asked again
    assert len(tube.fake.named("comment_threads")) == calls
    await tube.redis.delete(*[key async for key in tube.redis.scan_iter("cmtfetch:*")])
    await open_post(tube)  # nothing new: nothing stored, nothing said
    assert len(tube.fake.named("comment_threads")) == calls + 1
    assert await stream(tube.redis, tube.world.wid) == []


async def test_opening_a_video_says_when_youtube_cannot_be_read(tube: Tube) -> None:
    seed(tube)
    await tube.poll()
    now = datetime.now(UTC)
    quota = YouTubeQuota(tube.redis)
    left = YOUTUBE_POLL_CEILING - await quota.used(now)
    assert await quota.take(left, ceiling=YOUTUBE_POLL_CEILING, now=now)
    with pytest.raises(ApiError) as limited:
        await open_post(tube)
    assert limited.value.code == "rate_limited"

    async with tube.world.engine.begin() as conn:
        await conn.execute(text("UPDATE social_accounts SET status = 'disconnected'"))
    with pytest.raises(ApiError) as gone:
        await open_post(tube)
    assert gone.value.code == "account_needs_reconnect"


# ---------------------------------------------------------------- deleted videos (C-246)


async def sync_posts(tube: Tube) -> None:
    await sync_account_media(
        tube.world.maker, tube.world.deps, workspace_id=tube.world.wid, account_id=tube.channel
    )


async def listed(tube: Tube) -> tuple[list[str], int]:
    """The Posts page's videos, and the menu's count of comments that need a reply."""
    now = datetime.now(UTC)
    with workspace_scope(tube.world.wid):
        async with tube.world.maker() as session:
            page = await list_posts(
                session, account_id=None, q=None, cursor=None, limit=24, now=now
            )
            counts = await queries.comment_counts(session, now=now)
            found = await queries.find_posts(session, limit=24)
    assert [i.id for i in found.items] == [i.id for i in page.items]
    return [i.platform_media_id for i in page.items], counts.needs_reply


async def test_a_sync_hides_a_deleted_video_and_shows_it_if_it_comes_back(tube: Tube) -> None:
    tube.fake.comment_threads.add(VIDEO, "Do you ship to Pune?")
    await tube.poll()
    await sync_posts(tube)
    assert await listed(tube) == ([VIDEO], 1)

    video = tube.fake.videos.pop(VIDEO)
    tube.fake.fail_on("get", PlatformError("platform_unavailable"))
    await sync_posts(tube)  # YouTube can't say: nothing is hidden
    assert await listed(tube) == ([VIDEO], 1)
    await sync_posts(tube)
    assert await listed(tube) == ([], 0)
    assert len(await tube.rows("SELECT id FROM comments")) == 1  # hidden, not erased

    tube.fake.videos[VIDEO] = video
    await sync_posts(tube)
    assert await listed(tube) == ([VIDEO], 1)


async def test_a_video_missing_from_the_list_but_still_on_youtube_stays(
    tube: Tube, monkeypatch: pytest.MonkeyPatch
) -> None:
    await sync_posts(tube)

    async def nothing(*args: Any, **kwargs: Any) -> list[Video]:
        return []

    monkeypatch.setattr(tube.fake, "recent_uploads", nothing)
    await sync_posts(tube)
    assert (await listed(tube))[0] == [VIDEO]


async def test_opening_a_deleted_video_hides_it_at_once(tube: Tube) -> None:
    await sync_posts(tube)
    tube.fake.fail_on(
        "comment_threads", PlatformError("platform_rejected", platform_code="videoNotFound")
    )
    with pytest.raises(ApiError) as gone:
        await open_post(tube)
    assert gone.value.code == "not_found"
    assert (await listed(tube))[0] == []


# ---------------------------------------------------------------- 30 days (C-247)


async def age(tube: Tube, days: int) -> None:
    """Everything of the channel as if YouTube was last asked ``days`` ago."""
    async with tube.world.engine.begin() as conn:
        for change in (
            "UPDATE media_items SET synced_at = now() - make_interval(days => :d)",
            "UPDATE comments SET platform_read_at = now() - make_interval(days => :d)",
            "UPDATE contacts SET created_at = now() - make_interval(days => :d)",
        ):
            await conn.execute(
                text(f"{change} WHERE social_account_id = :a"), {"d": days, "a": tube.channel}
            )


async def refresh(tube: Tube) -> None:
    await youtube_retention.refresh_account(
        tube.world.maker,
        tube.redis,
        tube.world.deps,
        workspace_id=tube.world.wid,
        account_id=tube.channel,
    )


COMMENTS = "SELECT platform_comment_id, text FROM comments ORDER BY commented_at"


async def test_old_youtube_data_is_read_again_and_what_is_gone_is_deleted(tube: Tube) -> None:
    ids = seed(tube)
    await tube.poll()
    await age(tube, 10)
    tube.fake.calls.clear()
    await refresh(tube)  # not due yet: only the channel's name is read
    assert tube.fake.named("comments_by_ids") == []

    await age(tube, 22)
    store = tube.fake.comment_threads
    store.items[ids["first"]].text = "Lovely crumb!!"
    del store.items[ids["third"]]
    tube.fake.videos[VIDEO] = replace(tube.fake.videos[VIDEO], description="A new description")
    await refresh(tube)

    kept = {r["platform_comment_id"]: r["text"] for r in await tube.rows(COMMENTS)}
    assert kept[ids["first"]] == "Lovely crumb!!"
    assert ids["third"] not in kept
    assert ids["second"] in kept
    [post] = await tube.rows("SELECT caption, comment_stats FROM media_items")
    assert post["caption"] == "A new description"
    assert post["comment_stats"]["total"] == len(kept)
    old = await tube.rows(
        "SELECT 1 FROM comments WHERE coalesce(platform_read_at, created_at) "
        "< now() - interval '1 day'"
    )
    assert old == []


async def test_a_video_deleted_on_youtube_goes_with_its_comments_and_commenters(tube: Tube) -> None:
    seed(tube)
    await tube.poll()
    await age(tube, 40)
    tube.fake.videos.clear()
    await refresh(tube)
    assert await tube.rows("SELECT 1 FROM media_items") == []
    assert await tube.rows(COMMENTS) == []
    assert (
        await tube.rows("SELECT 1 FROM contacts WHERE social_account_id = :a", a=tube.channel) == []
    )


async def test_data_is_deleted_at_29_days_when_youtube_cannot_be_asked(tube: Tube) -> None:
    seed(tube)
    await tube.poll()
    tube.fake.revoke_access("fake-refresh-test")
    async with tube.world.engine.begin() as conn:
        await conn.execute(
            text("UPDATE social_accounts SET status = 'needs_reconnect' WHERE id = :a"),
            {"a": tube.channel},
        )
    await age(tube, 25)
    await refresh(tube)
    assert await tube.rows(COMMENTS) != []
    await age(tube, 30)
    await refresh(tube)
    assert await tube.rows(COMMENTS) == []
    assert await tube.rows("SELECT 1 FROM media_items") == []


async def test_a_channel_to_reconnect_is_queued_for_its_clean_up_too(tube: Tube) -> None:
    async with tube.world.engine.begin() as conn:
        await conn.execute(text("UPDATE social_accounts SET status = 'needs_reconnect'"))
    assert await dispatch_refreshes(tube.world.maker) == 1
    [job] = await jobs("refresh_youtube_data")
    assert job["args"]["account_id"] == str(tube.channel)
