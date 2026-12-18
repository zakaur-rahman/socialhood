"""GR-48: post approval. With the workspace's "posts need approval" on, an agent's Schedule, Add
to queue and Publish now leave the post waiting; owners and admins schedule directly, and approve
or send back waiting posts. The dispatcher never claims a waiting post."""

from __future__ import annotations

from datetime import timedelta
from typing import Any

import httpx
import pytest
from fastapi import FastAPI
from sqlalchemy.ext.asyncio import AsyncEngine

from socialhood.db.engine import make_sessionmaker
from socialhood.jobs.tasks import publishing as publish_jobs
from tests.support.api import Clerk, sign_in
from tests.support.ingest import jobs
from tests.support.publishing_api import Shop, iso, later, open_shop, parse


@pytest.fixture
async def shop(app: FastAPI, client: httpx.AsyncClient, clerk: Clerk, engine: AsyncEngine) -> Shop:
    return await open_shop(app, client, clerk, engine)


async def _agent(shop: Shop, role: str = "agent") -> tuple[Shop, str]:
    """The shop as a new member with ``role``, and their user id."""
    clerk_id, me = await sign_in(
        shop.client, shop.clerk, email=f"{role}@example.com", first_name="Ravi"
    )
    await shop.execute(
        "INSERT INTO workspace_members (workspace_id, user_id, role) VALUES (:w, :u, :r)",
        w=shop.wid,
        u=me["id"],
        r=role,
    )
    other = Shop(
        shop.app,
        shop.client,
        shop.engine,
        shop.redis,
        shop.clerk,
        clerk_id,
        shop.wid,
        shop.account_id,
        shop.clerk.headers(clerk_id),
    )
    return other, me["id"]


async def _approval(shop: Shop, on: bool = True) -> None:
    await shop.ok("PATCH", "", {"posts_need_approval": on})


async def _notes(shop: Shop, type_: str) -> list[dict[str, Any]]:
    return await shop.rows(
        "SELECT user_id, title, body, link FROM notifications WHERE type = :t ORDER BY created_at",
        t=type_,
    )


async def _waiting(shop: Shop, agent: Shop, **body: Any) -> dict[str, Any]:
    post = await agent.ready_draft(**body)
    out: dict[str, Any] = await agent.ok(
        "POST", f"/scheduled-posts/{post['id']}/schedule", {"publish_at": iso(later(days=1))}
    )
    assert out["status"] == "pending_approval"
    return out


async def test_the_switch_is_off_by_default_and_only_owners_and_admins_change_it(
    shop: Shop,
) -> None:
    assert (await shop.ok("GET", ""))["posts_need_approval"] is False
    agent, _ = await _agent(shop)
    denied = await agent.problem("PATCH", "", {"posts_need_approval": True}, status=403)
    assert denied["code"] == "forbidden"
    await _approval(shop)
    assert (await agent.ok("GET", ""))["posts_need_approval"] is True


async def test_agents_cant_write_posts_while_approval_is_off(shop: Shop) -> None:
    agent, _ = await _agent(shop)
    await agent.problem("GET", "/scheduled-posts", status=403)
    await agent.problem("POST", "/scheduled-posts", {}, status=403)


async def test_an_agents_scheduled_post_waits_and_the_owners_are_told(shop: Shop) -> None:
    await _approval(shop)
    agent, agent_id = await _agent(shop)
    at = later(days=1).replace(microsecond=0)
    post = await agent.ready_draft()

    out = await agent.ok("POST", f"/scheduled-posts/{post['id']}/schedule", {"publish_at": iso(at)})

    assert out["status"] == "pending_approval"
    assert parse(out["publish_at"]) == at
    assert out["format"] == "image"
    # Not counted until it is approved.
    assert (
        await shop.rows(
            "SELECT used FROM usage_counters WHERE metric = 'scheduled_posts' AND used > 0"
        )
        == []
    )
    [note] = await _notes(shop, "post_awaiting_approval")
    assert note["link"] == f"/schedule/{post['id']}"
    assert note["title"] == "An image post is waiting for approval"
    assert note["body"].endswith("sent it for approval. Approve it or send it back.")
    assert str(note["user_id"]) != agent_id  # owners and admins only
    pending = await shop.ok("GET", "/scheduled-posts", view="pending")
    assert [p["id"] for p in pending["items"]] == [post["id"]]
    scheduled = await shop.ok("GET", "/scheduled-posts", view="scheduled")
    assert scheduled["items"] == []


async def test_queue_and_publish_now_wait_too(shop: Shop, queue: None) -> None:
    await _approval(shop)
    agent, _ = await _agent(shop)
    post = await agent.ready_draft()

    response = await agent.call("POST", f"/scheduled-posts/{post['id']}/publish-now")

    assert response.status_code == 202, response.text
    assert response.json()["status"] == "pending_approval"
    assert await jobs("publish_target") == []


async def test_owners_and_admins_schedule_directly(shop: Shop) -> None:
    await _approval(shop)
    admin, _ = await _agent(shop, "admin")
    assert (await shop.scheduled())["status"] == "scheduled"
    assert (await admin.scheduled())["status"] == "scheduled"


async def test_approve_schedules_the_post_and_tells_the_author(shop: Shop) -> None:
    await _approval(shop)
    agent, agent_id = await _agent(shop)
    post = await _waiting(shop, agent)

    out = await shop.ok("POST", f"/scheduled-posts/{post['id']}/approve", {})

    assert out["status"] == "scheduled"
    assert out["publish_at"] == post["publish_at"]
    assert out["reviewed_at"] is not None
    counter = await shop.one("SELECT used FROM usage_counters WHERE metric = 'scheduled_posts'")
    assert counter["used"] == 1
    [note] = await _notes(shop, "post_approved")
    assert str(note["user_id"]) == agent_id
    assert note["title"].endswith(" approved your post")
    again = await shop.problem("POST", f"/scheduled-posts/{post['id']}/approve", {}, status=409)
    assert again["code"] == "conflict"


async def test_approving_a_post_whose_time_has_passed_asks_for_a_new_one(
    shop: Shop, queue: None
) -> None:
    await _approval(shop)
    agent, _ = await _agent(shop)
    post = await _waiting(shop, agent)
    await shop.execute(
        "UPDATE scheduled_posts SET publish_at = now() - interval '1 hour' WHERE id = :p",
        p=post["id"],
    )

    problem = await shop.problem("POST", f"/scheduled-posts/{post['id']}/approve", {}, status=409)
    assert problem["detail"] == "This post's time has passed. Pick a new time or publish it now."

    at = later(hours=3).replace(microsecond=0)
    moved = await shop.ok("POST", f"/scheduled-posts/{post['id']}/approve", {"publish_at": iso(at)})
    assert (moved["status"], parse(moved["publish_at"])) == ("scheduled", at)


async def test_approve_now_publishes_at_once(shop: Shop, queue: None) -> None:
    await _approval(shop)
    agent, _ = await _agent(shop)
    post = await _waiting(shop, agent)

    out = await shop.ok("POST", f"/scheduled-posts/{post['id']}/approve", {"now": True})

    assert out["status"] == "scheduled"
    assert len(await jobs("publish_target")) == 1


async def test_send_back_makes_a_draft_with_the_note(shop: Shop) -> None:
    await _approval(shop)
    agent, agent_id = await _agent(shop)
    post = await _waiting(shop, agent)

    out = await shop.ok(
        "POST", f"/scheduled-posts/{post['id']}/send-back", {"note": "  Use the summer photo.  "}
    )

    assert (out["status"], out["review_note"]) == ("draft", "Use the summer photo.")
    assert out["publish_at"] == post["publish_at"]
    [note] = await _notes(shop, "post_sent_back")
    assert (str(note["user_id"]), note["body"]) == (agent_id, "Use the summer photo.")
    # The author sees the note on the draft, and sending it again clears it.
    seen = await agent.ok("GET", f"/scheduled-posts/{post['id']}")
    assert seen["review_note"] == "Use the summer photo."
    again = await agent.ok(
        "POST", f"/scheduled-posts/{post['id']}/schedule", {"publish_at": iso(later(days=2))}
    )
    assert (again["status"], again["review_note"]) == ("pending_approval", None)


async def test_agents_cant_approve_send_back_or_change_scheduled_posts(shop: Shop) -> None:
    await _approval(shop)
    agent, _ = await _agent(shop)
    post = await _waiting(shop, agent)
    scheduled = await shop.scheduled()

    for action in ("approve", "send-back"):
        denied = await agent.problem(
            "POST", f"/scheduled-posts/{post['id']}/{action}", {}, status=403
        )
        assert denied["code"] == "forbidden"
    await agent.problem("POST", f"/scheduled-posts/{scheduled['id']}/unschedule", status=403)
    await agent.problem("DELETE", f"/scheduled-posts/{scheduled['id']}", status=403)


async def test_the_author_edits_a_waiting_post_and_it_keeps_waiting(shop: Shop) -> None:
    await _approval(shop)
    agent, _ = await _agent(shop)
    post = await _waiting(shop, agent)

    out = await agent.ok(
        "PUT",
        f"/scheduled-posts/{post['id']}",
        {
            "targets": [{"social_account_id": str(shop.account_id)}],
            "asset_ids": [a["id"] for a in post["assets"]],
            "caption": "New words",
            "publish_at": post["publish_at"],
        },
    )
    assert (out["status"], out["caption"]) == ("pending_approval", "New words")

    draft = await agent.ok("POST", f"/scheduled-posts/{post['id']}/unschedule")
    assert draft["status"] == "draft"


async def test_turning_the_switch_off_leaves_waiting_posts_waiting(shop: Shop) -> None:
    await _approval(shop)
    agent, _ = await _agent(shop)
    post = await _waiting(shop, agent)

    await _approval(shop, on=False)

    assert (await shop.ok("GET", f"/scheduled-posts/{post['id']}"))["status"] == "pending_approval"
    assert (await shop.ok("POST", f"/scheduled-posts/{post['id']}/approve", {}))[
        "status"
    ] == "scheduled"


async def test_the_dispatcher_never_claims_a_waiting_post(shop: Shop) -> None:
    await _approval(shop)
    agent, _ = await _agent(shop)
    post = await _waiting(shop, agent)
    await shop.execute(
        "UPDATE scheduled_posts SET publish_at = now() - interval '1 minute' WHERE id = :p",
        p=post["id"],
    )

    claimed = await publish_jobs.dispatch_due(
        make_sessionmaker(shop.engine), shop.redis, later(minutes=1) + timedelta(seconds=1)
    )

    assert claimed == []
    row = await shop.one("SELECT status FROM scheduled_posts WHERE id = :p", p=post["id"])
    assert row["status"] == "pending_approval"
