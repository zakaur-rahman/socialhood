"""Ask Amplychat's bridge to the MCP tools (C-231; docs/architecture/ask-actions/01-design.md).

The owner's rule: Ask can do what an AI app can do over MCP. So Ask doesn't get a second copy of
any action: each bridged tool is an Ask ``ToolSpec`` whose handler runs the MCP tool's own
handler in-process, for the member who asked.

- **Read tools** (``READS``): the MCP result is the step's result.
- **Change tools** (``CHANGES``): offered only where the workspace lets Ask make changes
  (``writes_allowed``: the policy's mode, capped by the plan like AI connections). The handler
  calls the MCP tool without ``confirmed``. A tool that previews (scheduling, publishing,
  automations, knowledge, imports) changed nothing: the preview becomes a pending approval
  (services/agent_actions.propose) and a card. A tool that needs no preview (saving or editing a
  draft post) did it at once, as over MCP, and the result says so.
- **Approve** (``execute``): the tool runs again for the approving member, first without
  ``confirmed`` (the workspace may have changed: a refusal leaves the approval pending), then
  with ``confirmed: true`` and that preview's token. The member's click is the agreement MCP
  asks an AI app to collect, so the token is made and used in one go.

What MCP's pipeline (mcp/calls.py) does around a handler, and what stands in for it here:
scopes and the per-connection limits don't apply (the member is signed in; Ask has its own
credits and run caps); the mode is ``writes_allowed``; the role is the tool's ``min_role``;
idempotency is the approval row (locked, decided once); the commit is the executor's or the
approve route's; ``after_commit`` steps and the audit mirror are handed to them.
"""

from __future__ import annotations

import uuid
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, ValidationError, create_model
from redis.asyncio import Redis
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from socialhood.agent.actions import ActionEnv, ActionSpec, Outcome, Summary
from socialhood.agent.registry import (
    SUMMARY_MAX_CHARS,
    DraftResult,
    Release,
    ToolContext,
    ToolRegistry,
    ToolResult,
    ToolSpec,
)
from socialhood.auth.deps import ROLE_RANK
from socialhood.billing.plans import current_plan
from socialhood.db.tenancy import require_workspace
from socialhood.errors import ApiError
from socialhood.mcp import audit
from socialhood.mcp.calls import _invalid, plan_cap
from socialhood.mcp.context import ToolCall
from socialhood.mcp.principal import McpPrincipal
from socialhood.mcp.registry import MCP_SCOPES, McpTool, WriteOutput
from socialhood.models.agent import AgentMode, RiskTier
from socialhood.models.identity import Role, Workspace
from socialhood.models.mcp import AiConnectionsMode, CredentialKind
from socialhood.platforms.deps import PlatformDeps
from socialhood.schemas.agent import ChangeAction
from socialhood.services.analytics.common import zone

ASK = "Ask Amplychat"
# What a preview's token is bound to in place of an API key or a connection: one fixed id, since
# the token never leaves this process (``execute`` makes it and uses it at once).
ASK_CREDENTIAL = uuid.UUID("a5c0a5c0-0000-4000-8000-000000000001")
HIDDEN = frozenset({"confirmed", "confirmation_token", "idempotency_key"})
# A result's own fields that aren't for Ask's planner or the card.
DROP = frozenset({"summary", "caveats", "confirmation_token", "duplicate_of_previous_call"})
TITLE_CHARS = 120
LINE_CHARS = 240

READ_ONLY = (
    "Ask Amplychat is set to read only in this workspace, so it can't make this change. An owner "
    "or admin can let it make changes in Settings, under Ask Amplychat."
)
ROLE_WORDS = "Your role in this workspace can't do this, as in the app. Ask an owner or admin."
NO_MEMBER = "Changes need a member to ask for them."
WAITING = "Nothing changes until you approve it."


@dataclass(frozen=True)
class Bridged:
    name: str  # the MCP tool, and the Ask tool
    label: str  # the live step, e.g. "Preparing a post"
    description: str  # for Ask's planner: no tokens, the approval card instead


READS: tuple[Bridged, ...] = (
    Bridged(
        "list_accounts",
        "Looking up your accounts",
        "The connected accounts with their ids, platform and what each can do. Use it for the "
        "account ids the change tools take.",
    ),
    Bridged(
        "list_media",
        "Looking through your media library",
        "Images and videos in the media library, newest first, with the media ids create_post "
        "takes.",
    ),
    Bridged(
        "get_scheduled_post",
        "Opening the post",
        "One draft, scheduled or published post in full: caption, media, accounts, time and its "
        "checklist.",
    ),
    Bridged(
        "get_best_times",
        "Finding your best times to post",
        "The best times to post for one account, from how its own posts did.",
    ),
    Bridged(
        "get_media_upload",
        "Checking the media import",
        "The state of a media import: uploaded, with its media id, or rejected, and why.",
    ),
)

CHANGES: tuple[Bridged, ...] = (
    Bridged(
        "create_post",
        "Preparing a post",
        "Create an Instagram or Facebook post, carousel, Reel or Story from media in the "
        "library: save it as a draft, schedule it, put it in the next free posting time, or "
        "publish it now. A draft is saved at once. Scheduling and publishing wait on a card for "
        "the member's approval; nothing is scheduled or published before that.",
    ),
    Bridged(
        "update_post",
        "Preparing a change to a post",
        "Change a draft or scheduled post: caption, first comment, media, accounts or time. Only "
        "the fields given change. A draft changes at once; changing a scheduled post, or giving "
        "a draft a time, waits for the member's approval.",
    ),
    Bridged(
        "cancel_post",
        "Preparing to cancel a post",
        "Cancel a scheduled post so it isn't published. Waits for the member's approval.",
    ),
    Bridged(
        "create_automation",
        "Preparing an automation",
        "Create a keyword automation for comments or DMs: the trigger, the keywords, the DM and "
        "the public replies. After the member approves it, it is saved switched off.",
    ),
    Bridged(
        "update_automation",
        "Preparing a change to an automation",
        "Change an automation's name, keywords, texts or posts. Only the fields given change. "
        "Waits for the member's approval.",
    ),
    Bridged(
        "activate_automation",
        "Preparing to switch an automation on",
        "Switch an automation on, so it replies to customers. Waits for the member's approval.",
    ),
    Bridged(
        "pause_automation",
        "Preparing to pause an automation",
        "Pause a live automation, so it stops replying. Waits for the member's approval.",
    ),
    Bridged(
        "add_knowledge",
        "Preparing a knowledge entry",
        "Add a text to the knowledge base. Waits for the member's approval here, and replies "
        "don't use it until someone approves it on the Knowledge page.",
    ),
    Bridged(
        "import_media_from_url",
        "Preparing a media import",
        "Import an image or video into the media library from a public link. Waits for the "
        "member's approval; then get_media_upload has its media id.",
    ),
    Bridged(
        "prepare_youtube_upload",
        "Preparing a YouTube upload",
        "Make a post for a YouTube channel and open its upload page, where the member drops the "
        "video file. Waits for the member's approval.",
    ),
    Bridged(
        "get_youtube_upload_status",
        "Checking the YouTube upload",
        "Whether a prepared YouTube upload has received its video, and where the video is. It "
        "saves what it finds, so it is with the change tools; it needs no approval.",
    ),
)
CHANGE_NAMES = frozenset(b.name for b in CHANGES)


# ---------------------------------------------------------------- results


class BridgeResult(ToolResult):
    """A bridged read tool's result: the MCP tool's structured result, as it gives it to an AI
    app (compact, capped, customer text in ``*_text`` fields)."""

    data: dict[str, Any]


class ChangeResult(DraftResult):
    """A bridged change tool's result. ``done`` false: it waits for approval and nothing has
    changed. ``done`` true: it was saved at once (a draft post), as over MCP."""

    done: bool
    approval_id: uuid.UUID | None = None
    data: dict[str, Any]  # the MCP result (ids to go on with: post_id, automation_id)


class ChangeArgs(BaseModel):
    """What an approval stores for a bridged change: the arguments exactly as they were given.
    Fields that weren't given stay out, because the MCP tools change only the fields sent."""

    model_config = ConfigDict(extra="forbid")

    arguments: dict[str, Any] = Field(default_factory=dict)


# ---------------------------------------------------------------- the workspace's mode


async def writes_allowed(session: AsyncSession) -> bool:
    """Whether Ask may make changes in the session's workspace: the policy's mode (anything but
    read_only), where the plan allows AI apps to make changes at all (mcp.calls.plan_cap)."""
    from socialhood.services import agent_runs  # imports the agent's tools: avoid the cycle

    policy = await agent_runs.load_policy(session)
    if policy.mode == AgentMode.READ_ONLY:
        return False
    return plan_cap(await current_plan(session)) is AiConnectionsMode.FULL


# ---------------------------------------------------------------- calling an MCP handler


async def tool_call(
    *,
    tool: McpTool[Any, Any],
    session: AsyncSession,
    sessionmaker: async_sessionmaker[AsyncSession],
    redis: Redis,
    deps: PlatformDeps,
    user_id: uuid.UUID | None,
    role: Role,
    now: datetime,
) -> ToolCall:
    """The ``ToolCall`` an MCP handler takes, for a signed-in member instead of a connection."""
    if user_id is None:
        raise ApiError("forbidden", NO_MEMBER)
    if ROLE_RANK[role] < ROLE_RANK[tool.min_role]:
        raise ApiError("forbidden", ROLE_WORDS)
    workspace = await session.get(Workspace, require_workspace())
    if workspace is None:
        raise ApiError("not_found", "This workspace no longer exists.")
    principal = McpPrincipal(
        workspace_id=workspace.id,
        user_id=user_id,
        role=role,
        scopes=MCP_SCOPES,
        credential=CredentialKind.API_KEY,  # unused: nothing here reads the credential's kind
        credential_id=ASK_CREDENTIAL,
        credential_label=ASK,
    )
    return ToolCall(
        principal=principal,
        session=session,
        sessionmaker=sessionmaker,
        redis=redis,
        settings=deps.settings,
        deps=deps,
        workspace=workspace,
        plan=await current_plan(session),
        mode=AiConnectionsMode.FULL,  # the caller checked writes_allowed for a change
        now=now,
        timezone=zone(workspace.timezone or "UTC"),
        tool_name=tool.name,
        client_name=ASK,
    )


def mcp_args(tool: McpTool[Any, Any], arguments: dict[str, Any]) -> Any:
    """The MCP tool's own input, from the arguments Ask was given (its validators run here)."""
    try:
        return tool.input_model.model_validate(arguments)
    except ValidationError as error:
        raise _invalid(error) from error


async def run(call: ToolCall, tool: McpTool[Any, Any], arguments: dict[str, Any]) -> Any:
    try:
        return await tool.handler(call, mcp_args(tool, arguments))
    except ValidationError as error:  # the app's models are stricter than a tool's schema
        raise _invalid(error) from error


def mirror(call: ToolCall) -> Callable[[], Awaitable[None]]:
    """The audit-log lines a change asked for (“Asha via Ask Amplychat”), for after the commit."""

    async def write() -> None:
        await audit.mirror(call.sessionmaker, call.principal, call.audit_notes, client_name=ASK)

    return write


# ---------------------------------------------------------------- what a card says


def _title(summary: str) -> str:
    """A preview's sentence as a card's heading: without “Preview:” and the “Nothing is … yet”
    that the card's own note says."""
    text = " ".join(summary.split()).removeprefix("Preview: ")
    cut = text.find(". Nothing ")
    if cut > 0:
        text = text[:cut]
    text = text.rstrip(".")
    text = text[:1].upper() + text[1:]
    return text if len(text) <= TITLE_CHARS else text[: TITLE_CHARS - 1].rstrip() + "…"


# A result's fields worth a line on the card, in order, with their label.
LINE_FIELDS: tuple[tuple[str, str], ...] = (
    ("name", "Name"),
    ("accounts", "Accounts"),
    ("account", "Account"),
    ("publish_at", "When"),
    ("format", "Format"),
    ("caption", "Caption"),
    ("first_comment", "First comment"),
    ("trigger", "Trigger"),
    ("keywords", "Keywords"),
    ("posts", "Posts"),
    ("dm_text", "DM"),
    ("public_replies", "Public replies"),
    ("title", "Title"),
    ("body_text", "Text"),
    ("source_url", "Link"),
    ("status", "Status after"),
)


def _lines(data: dict[str, Any], caveats: list[str]) -> list[str]:
    lines = []
    for key, label in LINE_FIELDS:
        value = data.get(key)
        if isinstance(value, list):
            value = ", ".join(str(v) for v in value)
        if value in (None, ""):
            continue
        text = " ".join(str(value).split())
        if len(text) > LINE_CHARS:
            text = text[: LINE_CHARS - 1].rstrip() + "…"
        lines.append(f"{label}: {text}")
    return (lines + [" ".join(c.split())[:LINE_CHARS] for c in caveats])[:20]


def summary_of(output: WriteOutput) -> Summary:
    data = output.model_dump(mode="json", exclude=set(DROP))
    return Summary(title=_title(output.summary), lines=_lines(data, output.caveats))


ResourceKind = Literal["post", "automation", "knowledge", "media"]


def resource_of(tool: str, data: dict[str, Any]) -> tuple[ResourceKind | None, str | None, str]:
    """What a change made, and the screen that shows it (relative to /w/{slug}/)."""
    if data.get("post_id"):
        return "post", str(data["post_id"]), f"schedule/{data['post_id']}"
    if data.get("automation_id"):
        return "automation", str(data["automation_id"]), f"automations/{data['automation_id']}"
    if data.get("source_id"):
        return "knowledge", str(data["source_id"]), "knowledge"
    if data.get("media_id"):
        return "media", str(data["media_id"]), "schedule"
    if "automation" in tool:
        return None, None, "automations"
    return None, None, "knowledge" if tool == "add_knowledge" else "schedule"


# ---------------------------------------------------------------- the Ask tools


def ask_input(model: type[BaseModel]) -> type[BaseModel]:
    """The MCP tool's input as Ask's planner sees it: without ``confirmed``, the token and the
    idempotency key, which are the bridge's to send. Unknown arguments are refused."""
    fields: dict[str, Any] = {
        name: (info.annotation, info)
        for name, info in model.model_fields.items()
        if name not in HIDDEN
    }
    return create_model(f"Ask{model.__name__}", __config__=ConfigDict(extra="forbid"), **fields)


def _mcp_tool(name: str) -> McpTool[Any, Any]:
    from socialhood.mcp.tools import load_tools

    tool = load_tools().get(name)
    if tool is None:
        raise RuntimeError(f"the MCP tool {name} is gone; update agent/mcp_bridge.py")
    return tool


async def _call_for(ctx: ToolContext, tool: McpTool[Any, Any]) -> ToolCall:
    if ctx.redis is None:
        raise RuntimeError("a bridged tool needs the run's Valkey connection")
    return await tool_call(
        tool=tool,
        session=ctx.session,
        sessionmaker=ctx.sessionmaker,
        redis=ctx.redis,
        deps=ctx.platform,
        user_id=ctx.principal.user_id,
        role=ctx.principal.role,
        now=ctx.now,
    )


def _sent(arguments: dict[str, Any]) -> dict[str, Any]:
    """The arguments without the ones only the bridge sends."""
    return {name: value for name, value in arguments.items() if name not in HIDDEN}


def _clip(text: str) -> str:
    compact = " ".join(text.split()) or "Done"
    if len(compact) <= SUMMARY_MAX_CHARS:
        return compact
    return compact[: SUMMARY_MAX_CHARS - 1].rstrip() + "…"


def _read_handler(tool: McpTool[Any, Any]) -> Callable[[ToolContext, Any], Awaitable[BridgeResult]]:
    async def handler(ctx: ToolContext, args: BaseModel) -> BridgeResult:
        call = await _call_for(ctx, tool)
        output = await run(call, tool, args.model_dump(mode="json", exclude_unset=True))
        data = output.model_dump(mode="json", exclude=set(DROP))
        await ctx.session.rollback()  # a read changes nothing, as in MCP's pipeline
        return BridgeResult(summary=_clip(output.summary), caveats=output.caveats, data=data)

    return handler


def _change_handler(
    tool: McpTool[Any, Any],
) -> Callable[[ToolContext, Any], Awaitable[ChangeResult]]:
    async def handler(ctx: ToolContext, args: BaseModel) -> ChangeResult:
        from socialhood.services import agent_actions  # imports the agent's tools

        if not await writes_allowed(ctx.session):
            raise ApiError("forbidden", READ_ONLY)
        call = await _call_for(ctx, tool)
        sent = _sent(args.model_dump(mode="json", exclude_unset=True))
        output: WriteOutput = await run(call, tool, sent)
        data = output.model_dump(mode="json", exclude=set(DROP))
        said = summary_of(output)
        _, _, route = resource_of(tool.name, data)
        if not output.preview:
            # The tool needed no preview (a draft post): it is done, as over MCP. The executor
            # commits it, then hands a post over and writes the audit lines.
            ctx.after_commit.extend(call.after_commit)
            ctx.after_commit.append(mirror(call))
            return ChangeResult(
                summary=_clip(output.summary),
                caveats=output.caveats,
                done=True,
                data=data,
                action_card=ChangeAction(
                    kind="change",
                    label="Open",
                    route=route,
                    tool=tool.name,
                    title=said.title,
                    lines=said.lines,
                ),
            )
        approval, _ = await agent_actions.propose(
            ctx, action(tool.name), ChangeArgs(arguments=sent), summary=said
        )
        return ChangeResult(
            summary=_clip(f"Waiting for approval, nothing has changed: {said.title}"),
            caveats=output.caveats,
            done=False,
            approval_id=approval.id,
            data=data,
            action_card=ChangeAction(
                kind="change",
                label="Review and approve",
                route=route,
                note=WAITING,
                tool=tool.name,
                title=said.title,
                lines=said.lines,
                approval_id=approval.id,
            ),
        )

    return handler


def register(registry: ToolRegistry) -> None:
    """Add the bridged tools to Ask's registry (agent/tools.load_tools)."""
    for bridged in READS:
        tool = _mcp_tool(bridged.name)
        if not tool.read_only:
            raise RuntimeError(f"{bridged.name} isn't a read tool any more")
        registry.register(
            ToolSpec(
                name=bridged.name,
                label=bridged.label,
                description=bridged.description,
                input_model=ask_input(tool.input_model),
                result_model=BridgeResult,
                tier=RiskTier.READ,
                release=Release.R1,
                min_role=tool.min_role,
                handler=_read_handler(tool),
            )
        )
    for bridged in CHANGES:
        tool = _mcp_tool(bridged.name)
        if tool.read_only or not issubclass(tool.output_model, WriteOutput):
            raise RuntimeError(f"{bridged.name} isn't a change tool any more")
        # The draft tier: what the tool itself does is prepare (a preview and its approval).
        # The one thing it does at once is what MCP does at once, a draft post, and only in a
        # workspace that lets Ask make changes.
        registry.register(
            ToolSpec(
                name=bridged.name,
                label=bridged.label,
                description=bridged.description,
                input_model=ask_input(tool.input_model),
                result_model=ChangeResult,
                tier=RiskTier.DRAFT,
                release=Release.R1,
                min_role=tool.min_role,
                changes=True,
                handler=_change_handler(tool),
            )
        )


# ---------------------------------------------------------------- approving a change


async def _check(env: ActionEnv, args: ChangeArgs) -> None:
    """Nothing here: ``execute`` previews first, and a preview is the tool's own check."""


def _execute(tool_name: str) -> Callable[[ActionEnv, ChangeArgs], Awaitable[Outcome]]:
    async def execute(env: ActionEnv, args: ChangeArgs) -> Outcome:
        if env.runtime is None:
            raise RuntimeError("a bridged change needs the app's resources")
        if not await writes_allowed(env.session):
            raise ApiError("forbidden", READ_ONLY)
        tool = _mcp_tool(tool_name)
        call = await tool_call(
            tool=tool,
            session=env.session,
            sessionmaker=env.runtime.sessionmaker,
            redis=env.runtime.redis,
            deps=env.runtime.deps,
            user_id=env.user_id,
            role=env.role,
            now=env.now,
        )
        sent = _sent(args.arguments)  # an edited approval can't bring its own confirmation
        output: WriteOutput = await run(call, tool, sent)
        if output.preview:
            confirmed = {
                **sent,
                "confirmed": True,
                "confirmation_token": output.confirmation_token,
            }
            output = await run(call, tool, confirmed)
            if output.preview:
                raise ApiError("conflict", "This change couldn't be confirmed. Ask for it again.")
        env.after_commit.extend(call.after_commit)
        env.after_commit.append(mirror(call))
        env.result = output
        data = output.model_dump(mode="json", exclude=set(DROP))
        kind, resource_id, route = resource_of(tool_name, data)
        return Outcome(
            summary=_clip(output.summary),
            resource_kind=kind,
            resource_id=uuid.UUID(resource_id) if resource_id else None,
            route=route,
        )

    return execute


async def _summarize(env: ActionEnv, args: ChangeArgs) -> Summary:
    """After ``execute``: what was done. (When proposing, the tool's handler passes the
    preview's words to ``agent_actions.propose`` itself.)"""
    if isinstance(env.result, WriteOutput):
        return summary_of(env.result)
    return Summary(title="A change", lines=[])


def action(tool_name: str) -> ActionSpec[ChangeArgs]:
    """The approvable action of a bridged change tool; ``agent.actions.action_for`` finds it by
    the tool's name."""
    tool = _mcp_tool(tool_name)
    return ActionSpec(
        tool=tool_name,
        key="change",
        noun="change",
        min_role=tool.min_role,
        args_model=ChangeArgs,
        check=_check,
        summarize=_summarize,
        execute=_execute(tool_name),
    )
