"""YouTube and AI apps. C-247, over MCP: nothing of YouTube is shown, and create_youtube_post only
prepares a post that a person approves in Amplychat. C-196, as Ask Amplychat runs them (the
bridge's own steps): prepare_youtube_upload's preview and confirmed call (the post, the open
upload, the upload page's ticket, the curl hint), get_youtube_upload_status finishing an upload
YouTube holds, and the upload page's ``youtube`` ticket (GET and complete)."""

from __future__ import annotations

import uuid
from datetime import UTC, datetime, timedelta
from typing import Any

import httpx
import pytest
from fastapi import FastAPI
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine

from socialhood.agent import mcp_bridge, orchestrator
from socialhood.db.engine import make_sessionmaker
from socialhood.db.tenancy import workspace_scope
from socialhood.db.youtube_hidden import hidden, youtube_hidden
from socialhood.errors import ApiError
from socialhood.mcp.tools import load_tools
from socialhood.models.identity import Role
from socialhood.platforms.deps import deps_from
from socialhood.platforms.youtube.fake import CHANNEL, SESSION_PREFIX, FakeYouTube
from tests.support.agent import make_agent_run
from tests.support.automations import make_comment, make_media_item
from tests.support.inbox import make_asset
from tests.support.mcp import READ_SCOPES, connect, error_of, make_key, structured
from tests.support.sending import Setup, clean_outbox
from tests.support.youtube import clear_upload_quota, make_channel

WRITE_SCOPES = (*READ_SCOPES, "posts:write", "ask")


@pytest.fixture(autouse=True)
def _outbox() -> Any:
    yield from clean_outbox()


@pytest.fixture
async def channel(mcp_app: FastAPI, mcp_setup: Setup, engine: AsyncEngine) -> uuid.UUID:
    await clear_upload_quota(mcp_app.state.redis)
    return await make_channel(engine, mcp_setup.wid)


@pytest.fixture
async def key(client: httpx.AsyncClient, mcp_setup: Setup) -> str:
    made, _ = await make_key(client, mcp_setup, *WRITE_SCOPES)
    return made


async def rows(engine: AsyncEngine, sql: str, **params: Any) -> list[dict[str, Any]]:
    async with engine.connect() as conn:
        return [dict(r._mapping) for r in await conn.execute(text(sql), params)]


def args(channel: uuid.UUID, **values: Any) -> dict[str, Any]:
    return {
        "account_id": str(channel),
        "title": "Sourdough in 60 seconds",
        "description": "How we fold the dough",
        "privacy": "public",
        "made_for_kids": False,
        "synthetic_media": False,
        "publish_at": (datetime.now(UTC) + timedelta(days=2)).isoformat(),
        "file_name": "bread.mp4",
        "file_size": 2048,
        **values,
    }


async def call(app: FastAPI, key: str, name: str, arguments: dict[str, Any]) -> Any:
    async with connect(app, key) as mcp:
        return await mcp.call_tool(name, arguments)


async def ask(app: FastAPI, setup: Setup, name: str, arguments: dict[str, Any]) -> dict[str, Any]:
    """A tool as Ask Amplychat runs it (agent/mcp_bridge.py), committed."""
    tool = load_tools().get(name)
    assert tool is not None
    state = app.state
    [owner] = await rows(state.engine, "SELECT id FROM users LIMIT 1")
    maker = make_sessionmaker(state.engine)
    with workspace_scope(uuid.UUID(setup.wid)):
        async with maker() as session:
            made = await mcp_bridge.tool_call(
                tool=tool,
                session=session,
                sessionmaker=maker,
                redis=state.redis,
                deps=deps_from(state.http, state.settings),
                user_id=owner["id"],
                role=Role.OWNER,
                now=datetime.now(UTC),
            )
            out = await mcp_bridge.run(made, tool, arguments)
            await session.commit()
        await mcp_bridge.mirror(made)()
    dumped: dict[str, Any] = out.model_dump(mode="json")
    return dumped


async def ask_confirmed(
    app: FastAPI, setup: Setup, name: str, arguments: dict[str, Any]
) -> dict[str, Any]:
    preview = await ask(app, setup, name, arguments)
    token = preview["confirmation_token"]
    return await ask(
        app, setup, name, {**arguments, "confirmed": True, "confirmation_token": token}
    )


async def test_prepare_is_previewed_then_opens_the_upload(
    mcp_app: FastAPI,
    mcp_setup: Setup,
    channel: uuid.UUID,
    engine: AsyncEngine,
    fake_youtube: FakeYouTube,
) -> None:
    preview = await ask(mcp_app, mcp_setup, "prepare_youtube_upload", args(channel))
    assert (preview["preview"], preview["post_id"]) == (True, None)
    assert preview["confirmation_token"]
    assert "UTC)" in preview["publish_at"]
    assert all(item["ok"] for item in preview["checklist"]), preview["checklist"]
    assert await rows(engine, "SELECT 1 FROM scheduled_posts") == []
    assert fake_youtube.inserts == 0  # nothing reaches YouTube in a preview

    done = await ask_confirmed(mcp_app, mcp_setup, "prepare_youtube_upload", args(channel))
    assert done["preview"] is False
    assert done["upload_url"].startswith(SESSION_PREFIX)
    assert done["chunk_bytes"] == 8 * 1024 * 1024
    assert done["upload_url"] in done["curl_hint"]
    assert '--upload-file "bread.mp4"' in done["curl_hint"]
    assert fake_youtube.inserts == 1
    [opened] = fake_youtube.named("open_session")
    assert (opened["size"], opened["metadata"]["privacy"]) == (2048, "private")
    [post] = await rows(engine, "SELECT id, status FROM scheduled_posts")
    assert (str(post["id"]), post["status"]) == (done["post_id"], "draft")
    [ticket] = await rows(engine, "SELECT * FROM mcp_uploads")
    assert ticket["kind"] == "youtube"
    assert done["upload_page_url"].endswith(f"/upload/{ticket['id']}")
    [audit] = await rows(engine, "SELECT * FROM audit_events WHERE action = 'post.created'")
    assert audit["target_id"] == done["post_id"]


async def test_made_for_kids_has_no_default(
    mcp_app: FastAPI, mcp_setup: Setup, channel: uuid.UUID
) -> None:
    missing = args(channel)
    del missing["made_for_kids"]
    with pytest.raises(ApiError):
        await ask(mcp_app, mcp_setup, "prepare_youtube_upload", missing)


async def test_only_a_youtube_channel_takes_an_upload(
    mcp_app: FastAPI, channel: uuid.UUID, mcp_setup: Setup
) -> None:
    with pytest.raises(ApiError) as refused:
        await ask(
            mcp_app,
            mcp_setup,
            "prepare_youtube_upload",
            args(channel, account_id=mcp_setup.account_id),
        )
    assert refused.value.code == "validation_error"


async def test_the_status_finishes_an_upload_youtube_holds(
    mcp_app: FastAPI,
    mcp_setup: Setup,
    channel: uuid.UUID,
    fake_youtube: FakeYouTube,
    engine: AsyncEngine,
) -> None:
    done = await ask_confirmed(mcp_app, mcp_setup, "prepare_youtube_upload", args(channel))
    status = await ask(
        mcp_app, mcp_setup, "get_youtube_upload_status", {"post_id": done["post_id"]}
    )
    assert (status["state"], status["route"], status["post_status"]) == (
        "uploading",
        "direct",
        "draft",
    )
    assert status["bytes_received"] == 0

    video = fake_youtube.finish_upload(done["upload_url"])  # Claude Code's curl
    status = await ask(
        mcp_app, mcp_setup, "get_youtube_upload_status", {"post_id": done["post_id"]}
    )
    assert (status["state"], status["post_status"], status["video_id"]) == (
        "scheduled",
        "scheduled",
        video.id,
    )
    assert status["url"] == f"https://www.youtube.com/watch?v={video.id}"
    [post] = await rows(engine, "SELECT status FROM scheduled_posts")
    assert post["status"] == "scheduled"


async def test_the_upload_page_s_youtube_ticket(
    mcp_app: FastAPI,
    channel: uuid.UUID,
    mcp_setup: Setup,
    client: httpx.AsyncClient,
    fake_youtube: FakeYouTube,
) -> None:
    done = await ask_confirmed(mcp_app, mcp_setup, "prepare_youtube_upload", args(channel))
    ticket_id = done["upload_page_url"].rsplit("/", 1)[1]
    url = f"/v1/w/{mcp_setup.wid}/mcp-uploads/{ticket_id}"

    got = (await client.get(url, headers=mcp_setup.headers)).json()
    assert (got["kind"], got["status"], got["upload"]) == ("youtube", "waiting", None)
    assert got["youtube"] == {
        "upload_url": done["upload_url"],
        "chunk_bytes": 8 * 1024 * 1024,
        "title": "Sourdough in 60 seconds",
        "channel_name": "Maple Bakery",
    }
    assert got["scheduled_post_id"] == done["post_id"]

    nothing = await client.post(f"{url}/complete", json={}, headers=mcp_setup.headers)
    assert nothing.status_code == 422

    video = fake_youtube.finish_upload(done["upload_url"])
    finished = await client.post(
        f"{url}/complete", json={"video_id": video.id}, headers=mcp_setup.headers
    )
    assert finished.status_code == 200, finished.text
    assert (finished.json()["status"], finished.json()["youtube"]) == ("uploaded", None)
    post = (
        await client.get(
            f"/v1/w/{mcp_setup.wid}/scheduled-posts/{done['post_id']}", headers=mcp_setup.headers
        )
    ).json()
    assert post["status"] == "scheduled"
    assert post["targets"][0]["youtube"]["video_id"] == video.id


# ---------------------------------------------------------------- C-247: AI apps


async def waiting(
    app: FastAPI, key: str, engine: AsyncEngine, setup: Setup, **values: Any
) -> tuple[dict[str, Any], str]:
    video = await make_asset(
        engine, workspace_id=setup.wid, purpose="post", resource_type="video", fmt="mp4"
    )
    arguments = {
        "channel": f"@{CHANNEL.handle}",
        "media_id": str(video),
        "title": "Sourdough in 60 seconds",
        "description": "How we fold the dough",
        "publish_at": (datetime.now(UTC) + timedelta(days=2)).isoformat(),
        **values,
    }
    return structured(await call(app, key, "create_youtube_post", arguments)), str(video)


@pytest.mark.parametrize("when", ["later", "now"])
async def test_an_ai_app_s_youtube_post_waits_for_a_person(
    mcp_app: FastAPI,
    key: str,
    channel: uuid.UUID,
    mcp_setup: Setup,
    client: httpx.AsyncClient,
    engine: AsyncEngine,
    fake_youtube: FakeYouTube,
    when: str,
) -> None:
    """The workspace doesn't ask for approval and the member is its owner: it still waits."""
    at = {} if when == "later" else {"publish_at": "now"}
    made, _ = await waiting(mcp_app, key, engine, mcp_setup, **at)
    assert made["status"] == "pending_approval"
    assert made["dashboard_url"].endswith(f"/schedule/{made['post_id']}")
    assert fake_youtube.calls == []  # YouTube wasn't contacted at all
    [note] = await rows(
        engine, "SELECT body, link FROM notifications WHERE type = 'post_awaiting_approval'"
    )
    assert "prepared it for" in note["body"]

    url = f"/v1/w/{mcp_setup.wid}/scheduled-posts/{made['post_id']}"
    options = (await client.get(url, headers=mcp_setup.headers)).json()["targets"][0]["options"]
    assert (options["made_for_kids"], options["synthetic_media"]) == (None, None)

    body: dict[str, Any] = {"now": when == "now"}
    refused = await client.post(f"{url}/approve", json=body, headers=mcp_setup.headers)
    assert refused.status_code == 422, refused.text
    assert refused.json()["errors"][0]["field"] == "targets.0.options.answers"
    assert (await client.get(url, headers=mcp_setup.headers)).json()["status"] == "pending_approval"

    body |= {"made_for_kids": False, "synthetic_media": True}
    approved = await client.post(f"{url}/approve", json=body, headers=mcp_setup.headers)
    assert approved.status_code == 200, approved.text
    assert approved.json()["status"] == "scheduled"
    options = approved.json()["targets"][0]["options"]
    assert (options["made_for_kids"], options["synthetic_media"]) == (False, True)


async def test_a_wrong_channel_name_tells_nothing_about_the_others(
    mcp_app: FastAPI, key: str, channel: uuid.UUID, mcp_setup: Setup, engine: AsyncEngine
) -> None:
    result = await call(
        mcp_app,
        key,
        "create_youtube_post",
        {
            "channel": "@someone",
            "media_id": str(uuid.uuid4()),
            "title": "Bread",
            "publish_at": "now",
        },
    )
    error = error_of(result)
    assert error["code"] == "validation_error"
    assert str(CHANNEL.handle) not in str(error)
    assert CHANNEL.title not in str(error)
    assert await rows(engine, "SELECT 1 FROM scheduled_posts") == []


async def test_ai_apps_see_nothing_of_youtube(
    mcp_app: FastAPI,
    key: str,
    channel: uuid.UUID,
    mcp_setup: Setup,
    client: httpx.AsyncClient,
    engine: AsyncEngine,
) -> None:
    made, video = await waiting(mcp_app, key, engine, mcp_setup)
    wid = uuid.UUID(mcp_setup.wid)
    item = await make_media_item(
        engine, workspace_id=wid, account_id=channel, caption="Bread on YouTube"
    )
    await make_comment(
        engine, workspace_id=wid, account_id=channel, media_item_id=item, text="Lovely crumb"
    )
    # A post for Instagram and YouTube together: changing it would change the video's text.
    mixed = await client.post(
        f"/v1/w/{mcp_setup.wid}/scheduled-posts",
        json={
            "targets": [
                {"social_account_id": mcp_setup.account_id},
                {"social_account_id": str(channel)},
            ],
            "caption": "Everywhere",
            "asset_ids": [video],
        },
        headers=mcp_setup.headers,
    )
    assert mixed.status_code in (200, 201), mixed.text

    accounts = structured(await call(mcp_app, key, "list_accounts", {}))
    assert {a["platform"] for a in accounts["items"]} == {"instagram"}
    listed = structured(await call(mcp_app, key, "list_scheduled_posts", {}))
    assert listed["items"] == []
    for post_id in (made["post_id"], mixed.json()["id"]):
        for name, more in (
            ("get_scheduled_post", {}),
            ("update_post", {"caption": "Changed"}),
            ("cancel_post", {}),
        ):
            result = await call(mcp_app, key, name, {"post_id": post_id, **more})
            assert error_of(result)["code"] == "not_found", name
    comments = await call(mcp_app, key, "get_post_comments_summary", {"post": str(item)})
    assert error_of(comments)["code"] == "not_found"
    async with connect(mcp_app, key) as mcp:
        names = {t.name for t in (await mcp.list_tools()).tools}
        assert "create_youtube_post" in names
        assert not names & {"prepare_youtube_upload", "get_youtube_upload_status"}
        with pytest.raises(Exception, match=r"(?i)unknown tool"):
            await mcp.call_tool("prepare_youtube_upload", args(channel))


async def test_the_public_api_leaves_out_youtube_commenters(
    mcp_app: FastAPI,
    channel: uuid.UUID,
    mcp_setup: Setup,
    client: httpx.AsyncClient,
    engine: AsyncEngine,
) -> None:
    raw, _ = await make_key(client, mcp_setup, "contacts:read")
    headers = {"Authorization": f"Bearer {raw}"}
    before = (await client.get("/public/v1/contacts", headers=headers)).json()["items"]
    async with engine.begin() as conn:
        made = await conn.scalar(
            text(
                "INSERT INTO contacts (workspace_id, social_account_id, platform_user_id, username)"
                " VALUES (:w, :a, 'UCviewer', 'Viewer') RETURNING id"
            ),
            {"w": mcp_setup.wid, "a": channel},
        )
    after = (await client.get("/public/v1/contacts", headers=headers)).json()["items"]
    assert [c["id"] for c in after] == [c["id"] for c in before]
    one = await client.get(f"/public/v1/contacts/{made}", headers=headers)
    assert one.status_code == 404
    in_app = await client.get(f"/v1/w/{mcp_setup.wid}/contacts/{made}", headers=mcp_setup.headers)
    assert in_app.status_code == 200  # the app itself still has them


async def test_an_answer_from_the_app_is_not_handed_to_an_ai_app(
    mcp_app: FastAPI, key: str, mcp_setup: Setup, engine: AsyncEngine
) -> None:
    asked = await make_agent_run(engine, workspace_id=mcp_setup.wid)
    result = await call(mcp_app, key, "get_ask_answer", {"ask_run_id": str(asked.id)})
    assert error_of(result)["code"] == "not_found"


@pytest.mark.parametrize("source", ["ask", "mcp"])
async def test_a_question_asked_over_mcp_is_answered_without_youtube(
    mcp_app: FastAPI,
    mcp_setup: Setup,
    engine: AsyncEngine,
    monkeypatch: pytest.MonkeyPatch,
    source: str,
) -> None:
    wid = uuid.UUID(mcp_setup.wid)
    asked = await make_agent_run(
        engine, workspace_id=wid, source=source, status="queued", completed_at=None
    )
    seen: list[bool] = []

    async def answer(*_: Any) -> Any:
        seen.append(hidden.get())
        raise orchestrator.RunStopped

    monkeypatch.setattr(orchestrator, "_answer", answer)
    state = mcp_app.state
    with workspace_scope(wid):
        await orchestrator.run(
            make_sessionmaker(engine),
            state.redis,
            deps_from(state.http, state.settings),
            run_id=asked.id,
            workspace_id=wid,
        )
    assert seen == [source == "mcp"]


async def test_every_table_can_be_read_without_youtube(
    engine: AsyncEngine, mcp_setup: Setup
) -> None:
    """The rule is made per table from its columns: each one must be valid SQL."""
    from sqlalchemy import select

    from socialhood.db.base import Base

    async with make_sessionmaker(engine)() as session:
        with workspace_scope(uuid.UUID(mcp_setup.wid)), youtube_hidden():
            for mapper in Base.registry.mappers:
                await session.execute(select(mapper.class_).limit(1))
