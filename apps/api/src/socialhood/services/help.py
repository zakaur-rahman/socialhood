"""The Help box (C-237): a member's message goes to our support inbox as an email they can be
answered from. It is not stored, and its text is never logged."""

from __future__ import annotations

import html
import uuid

import httpx
from sqlalchemy.ext.asyncio import AsyncSession

from socialhood.auth.deps import WorkspaceContext
from socialhood.billing import plans
from socialhood.errors import ApiError
from socialhood.notify.email import EmailError, EmailMessage
from socialhood.notify.registry import get_email_sender
from socialhood.observability.logging import get_logger
from socialhood.schemas.help import HelpMessage
from socialhood.settings import Settings

log = get_logger(__name__)

SUPPORT_EMAIL = "support@amplychat.com"
SUBJECT_CHARS = 80


async def send(
    session: AsyncSession,
    ctx: WorkspaceContext,
    body: HelpMessage,
    *,
    http: httpx.AsyncClient,
    settings: Settings,
) -> None:
    line = " ".join(body.message.split())  # a subject is one line
    subject = line if len(line) <= SUBJECT_CHARS else f"{line[: SUBJECT_CHARS - 1]}…"
    sender = f"{ctx.user.name} <{ctx.user.email}>" if ctx.user.name else ctx.user.email
    text = "\n".join(
        [
            body.message,
            "",
            "--",
            f"From: {sender} ({ctx.role})",
            f"Workspace: {ctx.workspace.name} ({ctx.workspace_id})",
            f"Plan: {plans.PLAN_NAMES[await plans.current_plan(session)]}",
            f"Page: {body.page or 'not given'}",
        ]
    )
    try:
        await get_email_sender(http, settings).send(
            EmailMessage(
                to=SUPPORT_EMAIL,
                subject=f"{body.kind.capitalize()}: {subject}",
                html=f'<div style="white-space:pre-wrap">{html.escape(text)}</div>',
                text=text,
                idempotency_key=f"help-{uuid.uuid4()}",
                reply_to=ctx.user.email or None,
                tags={"template": "help_message"},
            )
        )
    except EmailError as error:
        log.warning("help_message_failed", http_status=error.status)
        raise ApiError(
            "service_unavailable",
            f"Couldn't send your message. Try again in a moment, or write to {SUPPORT_EMAIL}.",
        ) from error
