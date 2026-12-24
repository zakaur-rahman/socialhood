"""C-237: the Help box emails our support inbox and says so when it couldn't."""

from __future__ import annotations

import httpx
import pytest
from fastapi import FastAPI
from sqlalchemy.ext.asyncio import AsyncEngine

from socialhood.notify.email import EmailError
from socialhood.notify.email_fake import FakeEmail
from tests.support.api import Clerk
from tests.support.publishing_api import Shop, open_shop


@pytest.fixture
async def shop(app: FastAPI, client: httpx.AsyncClient, clerk: Clerk, engine: AsyncEngine) -> Shop:
    return await open_shop(app, client, clerk, engine)


async def test_a_message_reaches_support_and_can_be_answered(
    shop: Shop, fake_email: FakeEmail
) -> None:
    response = await shop.call(
        "POST",
        "/help-messages",
        {
            "kind": "problem",
            "message": "  The <b>calendar</b>\nis empty  ",
            "page": "/w/maple/schedule",
        },
    )
    assert response.status_code == 204, response.text
    [email] = fake_email.outbox
    [user] = await shop.rows("SELECT email FROM users")
    assert email.to == "support@amplychat.com"
    assert email.reply_to == user["email"]
    assert email.subject == "Problem: The <b>calendar</b> is empty"  # one line
    for part in ("The <b>calendar</b>\nis empty", "/w/maple/schedule", "Plan: ", "(owner)"):
        assert part in email.text
    assert "<b>" not in email.html  # what a member types is never markup


async def test_a_failed_send_is_not_reported_as_sent(shop: Shop, fake_email: FakeEmail) -> None:
    fake_email.fail_next(EmailError("Resend timed out", retryable=True))
    response = await shop.call("POST", "/help-messages", {"kind": "idea", "message": "Dark charts"})
    assert response.status_code == 503
    assert "support@amplychat.com" in response.json()["detail"]


@pytest.mark.parametrize("message", ["   ", "x" * 4001])
async def test_an_empty_or_too_long_message_is_refused(
    shop: Shop, fake_email: FakeEmail, message: str
) -> None:
    response = await shop.call("POST", "/help-messages", {"kind": "question", "message": message})
    assert response.status_code == 422
    assert fake_email.outbox == []


async def test_ten_messages_an_hour(shop: Shop, fake_email: FakeEmail) -> None:
    body = {"kind": "question", "message": "Hello"}
    codes = [(await shop.call("POST", "/help-messages", body)).status_code for _ in range(11)]
    assert codes == [204] * 10 + [429]
    assert len(fake_email.outbox) == 10
