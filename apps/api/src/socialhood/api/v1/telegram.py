"""Telegram: start connecting (C-239). The rest happens in Telegram (services/telegram_connect);
the account then appears in the workspace's list."""

from __future__ import annotations

from fastapi import APIRouter, Request

from socialhood.auth.deps import CanManageChannels, Session
from socialhood.billing.plans import current_plan
from socialhood.platforms.deps import deps_from
from socialhood.schemas.telegram import TelegramConnectStart
from socialhood.services import telegram_connect

router = APIRouter(prefix="/v1/w/{wid}", tags=["telegram"])


@router.post("/social-accounts/telegram/connect", operation_id="start_telegram_connect")
async def start_telegram_connect(
    request: Request, ctx: CanManageChannels, session: Session
) -> TelegramConnectStart:
    """The bot's address to open in Telegram, good for one hour. 404 where Telegram isn't switched
    on, 503 until the bot is set up, 402 over accounts_per_platform or Free's channels in total."""
    deps = deps_from(request.app.state.http, request.app.state.settings)
    telegram_connect.require_enabled(deps, ctx.workspace_id, ctx.workspace.slug)
    return await telegram_connect.start(
        session,
        request.app.state.redis,
        deps,
        workspace=ctx.workspace,
        user_id=ctx.user.id,
        plan=await current_plan(session),
    )
