"""The Help box in the dashboard (C-237). Any member; the rules are in services/help.py."""

from __future__ import annotations

from fastapi import APIRouter, Request

from socialhood.api import ratelimit
from socialhood.auth.deps import AnyMember, Session
from socialhood.schemas.help import HelpMessage
from socialhood.services import help as help_service

router = APIRouter(prefix="/v1/w/{wid}", tags=["help"])


@router.post(
    "/help-messages",
    status_code=204,
    operation_id="send_help_message",
    dependencies=[ratelimit.HELP],
)
async def send_help_message(
    request: Request, body: HelpMessage, ctx: AnyMember, session: Session
) -> None:
    """Email a question, a problem or an idea to Amplychat's support, with the member's address
    to reply to, the workspace, its plan and the page. 503 when it couldn't be sent, so the
    member can try again."""
    await help_service.send(
        session, ctx, body, http=request.app.state.http, settings=request.app.state.settings
    )
