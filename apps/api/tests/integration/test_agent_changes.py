"""Ask Amplychat makes changes through the MCP tools (C-231; agent/mcp_bridge.py): the workspace
chooses read only or read and write, a change waits for a member's approval, approving runs the
MCP tool itself, and a draft post is saved at once, as over MCP.

Like test_agent_actions.py, the tools are called with a ToolContext for a real step (what the
executor does), so the bridge, the gateway and the routes are the real ones; only the model's
choice of tool is skipped."""

# ruff: noqa: F811  (``team`` is test_agent_actions.py's fixture, imported for pytest)
from __future__ import annotations

import uuid
from collections.abc import AsyncIterator
from datetime import UTC, datetime, timedelta
from typing import Any
from zoneinfo import ZoneInfo

import httpx
import pytest
from redis.asyncio import Redis
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession

from socialhood.agent import mcp_bridge
from socialhood.agent.planner import CHANGES_OFF, CHANGES_ON, system_prompt
from socialhood.agent.registry import Principal, ToolContext
from socialhood.agent.tools import load_tools
from socialhood.db.engine import make_sessionmaker
from socialhood.db.tenancy import workspace_scope
from socialhood.errors import ApiError
from socialhood.models.identity import Role
from socialhood.platforms.deps import PlatformDeps, deps_from
from socialhood.settings import Settings
from tests.integration.test_agent_actions import decide, team  # noqa: F401
from tests.integration.test_agent_api import Team
from tests.support.agent import make_agent_run
from tests.support.agent_runtime import Desk, Script, call, say
from tests.support.agent_tools import tool_platform
from tests.support.analysis import add_owner_member
from tests.support.inbox import make_account, make_asset, make_workspace

POLICY = {
    "permissions": {
        "send_replies": False,
        "schedule_messages": False,
        "schedule_posts": False,
        "create_automations": False,
        "delete_automations": False,
        "bulk_actions": False,
    },
    "limits": {"bulk_max": 50, "writes_per_hour": 30, "writes_per_day": 200},
}
NOTE = {"type": "text", "title": "Opening hours", "body": "We open 9 to 6, Monday to Saturday."}


@pytest.fixture
async def platform(api_settings: Settings) -> AsyncIterator[PlatformDeps]:
    async with tool_platform(api_settings) as deps:
        yield deps


async def set_mode(team: Team, mode: str, who: str | None = None) -> Any:
    headers = team.clerk.headers(who or team.owner)
    return await team.client.put(
        team.url("/agent/policy"), headers=headers, json={"mode": mode, **POLICY}
    )


async def change(
    team: Team,
    platform: PlatformDeps,
    name: str,
    args: dict[str, Any],
    *,
    role: Role = Role.OWNER,
    user_id: str | None = None,
) -> Any:
    """Call bridged tool ``name`` for a running step, as the executor does: the handler, the
    commit, then the work it left for after the commit."""
    made = await make_agent_run(
        team.engine,
        workspace_id=team.wid,
        requested_by_user_id=user_id or team.owner_id,
        status="running",
        answer=None,
        answer_refs=[],
        completed_at=None,
        steps=[{"tool": name, "tier": "draft", "args": args, "status": "running"}],
    )
    spec = load_tools().get(name)
    assert spec is not None
    with workspace_scope(uuid.UUID(team.wid)):
        async with AsyncSession(team.engine, expire_on_commit=False) as session:
            ctx = ToolContext(
                session=session,
                sessionmaker=make_sessionmaker(team.engine),
                platform=platform,
                workspace_id=uuid.UUID(team.wid),
                timezone=ZoneInfo("Asia/Kolkata"),
                now=datetime.now(UTC),
                principal=Principal(user_id=uuid.UUID(user_id or team.owner_id), role=role),
                run_id=made.id,
                step_id=made.step_ids[0],
                step_key=f"{made.id}:0",
                redis=team.redis,
            )
            result = await spec.handler(ctx, spec.input_model.model_validate(args))
            await session.commit()
            for hook in ctx.after_commit:
                await hook()
    assert isinstance(result, spec.result_model)
    return result


async def count(team: Team, table: str) -> int:
    [row] = await team.rows(f"SELECT count(*) AS n FROM {table}")  # noqa: S608
    return int(row["n"])


# ---------------------------------------------------------------- the switch


async def test_the_mode_is_read_only_until_an_owner_or_admin_changes_it(team: Team) -> None:
    assert (await team.get("/agent/policy")).json()["mode"] == "read_only"
    assert (await set_mode(team, "copilot", who=team.member)).status_code == 403
    for built_later in ("supervised", "autonomous"):
        refused = await set_mode(team, built_later)
        assert (refused.status_code, refused.json()["code"]) == (409, "conflict")
    assert (await team.get("/agent/policy")).json()["mode"] == "read_only"

    saved = await set_mode(team, "copilot")
    assert saved.status_code == 200, saved.text
    assert (saved.json()["mode"], saved.json()["updated_by"]["id"]) == ("copilot", team.owner_id)
    assert (await team.get("/agent/policy")).json()["mode"] == "copilot"
    assert (await set_mode(team, "read_only")).json()["mode"] == "read_only"


async def test_read_only_offers_no_change_tool_and_refuses_one(
    team: Team, platform: PlatformDeps
) -> None:
    tools = load_tools()
    offered = {spec.name for spec in tools.available(role=Role.OWNER, changes=False)}
    assert offered.isdisjoint(mcp_bridge.CHANGE_NAMES)
    assert {"list_media", "list_accounts", "propose_flow"} <= offered  # reads and proposals stay
    assert {s.name for s in tools.available(role=Role.OWNER)} >= mcp_bridge.CHANGE_NAMES
    # A team member has none of the owners' and admins' change tools in either mode.
    assert "create_post" not in {s.name for s in tools.available(role=Role.AGENT)}

    with pytest.raises(ApiError) as caught:
        await change(team, platform, "add_knowledge", NOTE)
    assert (caught.value.code, caught.value.detail) == ("forbidden", mcp_bridge.READ_ONLY)
    assert await count(team, "agent_approvals") == 0


def test_the_prompt_says_which_mode_it_is() -> None:
    assert "{changes_rule}" not in CHANGES_OFF + CHANGES_ON
    assert CHANGES_OFF.startswith("- You can't change anything yourself")
    assert "nothing changes until they approve" in CHANGES_ON
    assert system_prompt.__kwdefaults__ == {"visuals": False, "changes": False}


# ---------------------------------------------------------------- a change waits, then runs


async def test_a_change_waits_for_approval_then_the_mcp_tool_runs(
    team: Team, platform: PlatformDeps
) -> None:
    await set_mode(team, "copilot")
    result = await change(team, platform, "add_knowledge", NOTE)
    assert (result.done, result.action_card.kind) == (False, "change")
    assert result.action_card.approval_id == result.approval_id
    assert result.action_card.note == mcp_bridge.WAITING
    assert "Title: Opening hours" in result.action_card.lines
    assert result.summary.startswith("Waiting for approval, nothing has changed: ")

    # Proposed, not saved: the arguments are kept exactly as given.
    assert await count(team, "knowledge_sources") == 0
    [row] = await team.rows("SELECT * FROM agent_approvals")
    assert (row["status"], row["payload"]["tool"]) == ("pending", "add_knowledge")
    assert row["payload"]["args"] == {"arguments": NOTE}

    listed = (await team.get("/agent/approvals")).json()["items"]
    assert [(a["tool"], a["label"], a["can_decide"]) for a in listed] == [
        ("add_knowledge", "Preparing a knowledge entry", True)
    ]
    # A team member can't approve what only owners and admins may do by hand.
    assert (await decide(team, result.approval_id, "approve", who=team.member)).status_code in (
        403,
        404,
    )

    approved = await decide(team, result.approval_id, "approve")
    assert approved.status_code == 200, approved.text
    body = approved.json()
    assert (body["status"], body["outcome"]["ok"]) == ("approved", True)
    assert (body["outcome"]["resource_kind"], body["outcome"]["route"]) == (
        "knowledge",
        "knowledge",
    )
    [source] = await team.rows("SELECT * FROM knowledge_sources")
    assert str(source["id"]) == body["outcome"]["resource_id"]
    [audit] = await team.rows("SELECT * FROM audit_events WHERE action = 'knowledge.created'")
    assert audit["actor_label"].endswith(" via Ask Amplychat")

    again = await decide(team, result.approval_id, "approve")
    assert again.status_code == 409
    assert await count(team, "knowledge_sources") == 1


async def test_a_rejected_change_saves_nothing(team: Team, platform: PlatformDeps) -> None:
    await set_mode(team, "copilot")
    result = await change(team, platform, "add_knowledge", NOTE)
    rejected = await decide(team, result.approval_id, "reject")
    assert (rejected.status_code, rejected.json()["status"]) == (200, "rejected")
    assert await count(team, "knowledge_sources") == 0


async def test_a_change_isnt_run_once_the_workspace_is_read_only_again(
    team: Team, platform: PlatformDeps
) -> None:
    await set_mode(team, "copilot")
    result = await change(team, platform, "add_knowledge", NOTE)
    await set_mode(team, "read_only")
    refused = await decide(team, result.approval_id, "approve")
    assert refused.status_code == 200, refused.text
    body = refused.json()
    assert (body["status"], body["outcome"]["ok"], body["outcome"]["error_code"]) == (
        "pending",
        False,
        "forbidden",
    )
    assert await count(team, "knowledge_sources") == 0


async def test_a_refusal_of_the_tool_is_the_steps_error(team: Team, platform: PlatformDeps) -> None:
    await set_mode(team, "copilot")
    with pytest.raises(ApiError) as caught:  # the MCP tool's own validation, in its words
        await change(team, platform, "add_knowledge", {"type": "faq", "body": "Yes."})
    assert caught.value.code == "validation_error"
    with pytest.raises(ApiError) as role:
        await change(team, platform, "add_knowledge", NOTE, role=Role.AGENT, user_id=team.member_id)
    assert (role.value.code, role.value.detail) == ("forbidden", mcp_bridge.ROLE_WORDS)
    assert await count(team, "agent_approvals") == 0


# ---------------------------------------------------------------- posts


async def post_args(team: Team, **values: Any) -> dict[str, Any]:
    account = await make_account(team.engine, team.wid)
    media = await make_asset(team.engine, workspace_id=team.wid, purpose="post", height=1350)
    return {
        "accounts": [str(account)],
        "media_ids": [str(media)],
        "caption": "Linen shirts are back #summer",
        **values,
    }


async def test_a_draft_post_is_saved_at_once_as_over_mcp(
    team: Team, platform: PlatformDeps
) -> None:
    await set_mode(team, "copilot")
    result = await change(team, platform, "create_post", await post_args(team, when="draft"))
    assert (result.done, result.approval_id, result.action_card.approval_id) == (True, None, None)
    assert result.summary.startswith("Saved a draft")
    [post] = await team.rows("SELECT id, status FROM scheduled_posts")
    assert post["status"] == "draft"
    assert result.action_card.route == f"schedule/{post['id']}"
    assert result.data["post_id"] == str(post["id"])
    assert await count(team, "agent_approvals") == 0
    [audit] = await team.rows("SELECT * FROM audit_events WHERE action = 'post.created'")
    assert audit["actor_label"].endswith(" via Ask Amplychat")


async def test_scheduling_a_post_waits_then_schedules(team: Team, platform: PlatformDeps) -> None:
    await set_mode(team, "copilot")
    when = (datetime.now(UTC) + timedelta(days=2)).isoformat()
    result = await change(team, platform, "create_post", await post_args(team, when=when))
    assert result.done is False
    assert any(line.startswith("When: ") for line in result.action_card.lines)
    assert "Caption: Linen shirts are back #summer" in result.action_card.lines
    assert await count(team, "scheduled_posts") == 0  # the preview left nothing behind

    approved = await decide(team, result.approval_id, "approve")
    assert approved.status_code == 200, approved.text
    outcome = approved.json()["outcome"]
    assert (outcome["ok"], outcome["resource_kind"]) == (True, "post")
    [post] = await team.rows("SELECT id, status FROM scheduled_posts")
    assert (post["status"], outcome["route"]) == ("scheduled", f"schedule/{post['id']}")
    assert outcome["summary"].startswith("Scheduled for ")
    # The team is told, as when an AI app does it, and it names Ask.
    [told] = await team.rows("SELECT title FROM notifications WHERE type = 'ai_post_change'")
    assert told["title"].startswith("Ask Amplychat scheduled ")


async def test_a_bridged_read_tool_returns_the_mcp_result(
    team: Team, platform: PlatformDeps
) -> None:
    await make_account(team.engine, team.wid)
    listed = await change(team, platform, "list_accounts", {})
    assert listed.data["items"][0]["platform"] == "instagram"
    assert listed.summary


# ---------------------------------------------------------------- a whole run


@pytest.fixture
async def desk(
    engine: AsyncEngine, redis: Redis, api_settings: Settings, clean_db: None
) -> AsyncIterator[Desk]:
    wid = await make_workspace(engine)
    await add_owner_member(engine, wid)
    async with engine.connect() as conn:
        owner = (
            await conn.execute(
                text("SELECT owner_user_id FROM workspaces WHERE id = :w"), {"w": wid}
            )
        ).scalar_one()
    async with httpx.AsyncClient() as http:
        yield Desk(engine, redis, deps_from(http, api_settings), wid, owner)


async def test_a_run_gets_the_change_tools_only_in_read_and_write(desk: Desk) -> None:
    """The planner, the executor and the bridge together, with the shipped tools: read only
    offers no change tool; read and write does, and a change becomes a card that waits."""
    asked = "Add our opening hours to the knowledge base"
    read_only = Script(say("I can't change anything here."))
    await desk.run(await desk.ask(asked), read_only, load_tools())
    assert not set(read_only.offered(0)) & mcp_bridge.CHANGE_NAMES
    assert {"list_media", "list_accounts"} <= set(read_only.offered(0))
    assert "You can't change anything yourself" in read_only.seen[0][1].instructions

    await desk.execute(
        "INSERT INTO agent_policies (workspace_id, mode) VALUES (:w, 'copilot')"
        " ON CONFLICT (workspace_id) DO UPDATE SET mode = 'copilot'",
        w=desk.wid,
    )
    run_id = await desk.ask(asked)
    script = Script(
        call("add_knowledge", **NOTE),
        say("I prepared the entry. It is waiting for your approval."),
    )
    await desk.run(run_id, script, load_tools())
    assert set(script.offered(0)) >= mcp_bridge.CHANGE_NAMES
    assert "nothing changes until they approve" in script.seen[0][1].instructions

    [step, _] = await desk.steps(run_id)
    assert (step["tool"], step["status"], step["decision"]) == (
        "add_knowledge",
        "succeeded",
        "approval",
    )
    assert step["result"]["done"] is False
    [approval] = await desk.rows("SELECT status, payload FROM agent_approvals")
    assert (approval["status"], approval["payload"]["args"]) == ("pending", {"arguments": NOTE})
    assert await desk.rows("SELECT 1 FROM knowledge_sources") == []
