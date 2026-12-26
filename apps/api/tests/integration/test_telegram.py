"""C-239: connecting a business's Telegram chats through our bot, and its messages: from the
Connections page to the inbox, over the real webhook route."""

from __future__ import annotations

import uuid
from datetime import UTC, datetime
from types import SimpleNamespace
from typing import Any
from urllib.parse import parse_qs, urlparse

import httpx
import pytest
from fastapi import FastAPI
from pydantic import SecretStr
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine

from socialhood.jobs.tasks import send as send_tasks
from socialhood.platforms.deps import deps_from
from socialhood.platforms.telegram.client import webhook_secret
from socialhood.security.crypto import TokenCipher
from socialhood.services.automations.runtime import Outcome
from socialhood.services.connections import IN_USE
from socialhood.services.ingest_followups import picture_id, refresh_contact_profile
from socialhood.services.sending import Delivery
from socialhood.services.webhook_handlers import telegram as handler
from socialhood.services.webhook_processing import process_event
from socialhood.settings import Settings
from tests.integration.test_flow_runs import save_flow, two_branch
from tests.support import runtime as automations
from tests.support.api import TOKEN_KEY, Clerk, sign_in
from tests.support.automations import make_automation
from tests.support.inbox import make_account
from tests.support.sending import context, use_app_runtime
from tests.support.telegram import (
    BUSINESS,
    CONNECTION_ID,
    CUSTOMER,
    TOKEN,
    FakeTelegram,
    business_message,
    button_update,
    connection,
    connection_update,
    start_update,
    tap_update,
    with_telegram,
)

pytest_plugins = ["tests.support.telegram"]


@pytest.fixture
def api_settings(api_settings: Settings) -> Settings:
    return with_telegram(api_settings)


class World:
    def __init__(
        self, app: FastAPI, client: httpx.AsyncClient, clerk: Clerk, engine: AsyncEngine
    ) -> None:
        self.app, self.client, self.clerk, self.engine = app, client, clerk, engine

    async def owner(self, email: str = "o@example.com") -> tuple[dict[str, str], dict[str, Any]]:
        clerk_id, me = await sign_in(self.client, self.clerk, email=email)
        return self.clerk.headers(clerk_id), me["workspaces"][0]

    async def start(self, headers: dict[str, str], wid: str) -> httpx.Response:
        return await self.client.post(
            f"/v1/w/{wid}/social-accounts/telegram/connect", headers=headers
        )

    async def token(self, headers: dict[str, str], wid: str) -> str:
        started = await self.start(headers, wid)
        assert started.status_code == 200, started.text
        assert started.json()["qr"].startswith("data:image/svg+xml")
        return parse_qs(urlparse(started.json()["url"]).query)["start"][0]

    async def tell(self, update: dict[str, Any]) -> None:
        """Telegram delivers one update, and the worker processes it."""
        secret = webhook_secret(self.app.state.settings) or ""
        response = await self.client.post(
            "/webhooks/telegram",
            json=update,
            headers={"X-Telegram-Bot-Api-Secret-Token": secret},
        )
        assert response.status_code == 200
        for row in await self.rows("SELECT id FROM webhook_events WHERE status = 'received'"):
            await process_event(self.app.state.sessionmaker, row["id"], self.app.state.redis)

    async def connect(self, headers: dict[str, str], wid: str) -> None:
        token = await self.token(headers, wid)
        await self.tell(start_update(token))
        await self.tell(button_update(f"connect:{token}"))
        await self.tell(connection_update())

    async def rows(self, sql: str) -> list[dict[str, Any]]:
        async with self.engine.connect() as conn:
            return [dict(r._mapping) for r in await conn.execute(text(sql))]

    async def accounts(self) -> list[dict[str, Any]]:
        return await self.rows("SELECT * FROM social_accounts ORDER BY created_at")


@pytest.fixture
async def world(
    app: FastAPI,
    client: httpx.AsyncClient,
    clerk: Clerk,
    engine: AsyncEngine,
    telegram: FakeTelegram,
    queue: None,
    monkeypatch: pytest.MonkeyPatch,
) -> World:
    state = app.state
    running = SimpleNamespace(settings=state.settings, redis=state.redis, http=state.http)
    monkeypatch.setattr(handler, "runtime", lambda: running)
    async for key in state.redis.scan_iter("telegram:*"):
        await state.redis.delete(key)
    return World(app, client, clerk, engine)


# ---------------------------------------------------------------- connecting


async def test_only_where_it_is_switched_on_and_set_up(
    world: World, telegram: FakeTelegram
) -> None:
    headers, ws = await world.owner()
    assert "telegram" in ws["features"]
    telegram.business_mode = False
    assert (await world.start(headers, ws["id"])).status_code == 503
    world.app.state.settings = with_telegram(world.app.state.settings, "")
    assert (await world.start(headers, ws["id"])).status_code == 404


async def test_connecting_asks_in_telegram_first(world: World, telegram: FakeTelegram) -> None:
    headers, ws = await world.owner()
    token = await world.token(headers, ws["id"])

    await world.tell(start_update(token))
    [asked] = telegram.said
    assert ws["name"] in asked["text"]
    assert "Amazon Bedrock" in asked["text"]
    assert await world.accounts() == []

    await world.tell(button_update(f"connect:{token}"))
    assert "@amplychat_bot" in telegram.said[-1]["text"]
    assert await world.accounts() == []

    await world.tell(connection_update())
    assert telegram.said[-1]["text"].startswith("Connected.")
    [acct] = await world.accounts()
    assert (acct["platform"], acct["platform_account_id"], acct["username"], acct["status"]) == (
        "telegram",
        str(BUSINESS["id"]),
        "maplebakery",
        "active",
    )
    assert TokenCipher([TOKEN_KEY]).decrypt(bytes(acct["access_token_enc"])) == CONNECTION_ID
    assert acct["ai_mode"] == "off"
    listed = (await world.client.get(f"/v1/w/{ws['id']}/social-accounts", headers=headers)).json()
    assert set(listed["items"][0]["capabilities"]) == {
        "dm_send",
        "dm_attachments",
        "read_receipts",
        "edit_sent",
    }

    await world.tell(start_update(token))  # the link worked once
    assert "expired" in telegram.said[-1]["text"]


async def test_start_again_before_adding_the_bot_repeats_the_last_step(
    world: World, telegram: FakeTelegram
) -> None:
    """C-240: after Connect the link is used up, but the account isn't connected yet."""
    headers, ws = await world.owner()
    token = await world.token(headers, ws["id"])
    await world.tell(start_update(token))
    await world.tell(button_update(f"connect:{token}"))
    last_step = telegram.said[-1]
    assert "Delete Sent Messages" in last_step["text"]
    [[button]] = last_step["reply_markup"]["inline_keyboard"]
    assert button["url"] == "tg://settings/business"

    for again in (start_update(token), start_update(None), button_update(f"connect:{token}")):
        await world.tell(again)
        assert telegram.said[-1]["text"] == last_step["text"]

    await world.tell(button_update(f"cancel:{token}"))
    assert telegram.said[-1]["text"] == "Nothing was connected."
    await world.tell(connection_update())
    assert await world.accounts() == []


async def test_nothing_is_connected_without_the_button(
    world: World, telegram: FakeTelegram
) -> None:
    headers, ws = await world.owner()
    token = await world.token(headers, ws["id"])
    await world.tell(start_update(token))
    await world.tell(connection_update())  # added the bot, never agreed
    assert await world.accounts() == []
    await world.tell(button_update(f"cancel:{token}"))
    await world.tell(button_update(f"connect:{token}"))
    assert await world.accounts() == []


async def test_a_bot_added_first_connects_at_the_button(
    world: World, telegram: FakeTelegram
) -> None:
    headers, ws = await world.owner()
    await world.tell(connection_update())
    telegram.known[CONNECTION_ID] = connection()
    token = await world.token(headers, ws["id"])
    await world.tell(start_update(token))
    await world.tell(button_update(f"connect:{token}"))
    [acct] = await world.accounts()
    assert acct["status"] == "active"


async def test_another_workspace_cannot_take_connected_chats(
    world: World, telegram: FakeTelegram
) -> None:
    headers, ws = await world.owner()
    await world.connect(headers, ws["id"])
    telegram.known[CONNECTION_ID] = connection()
    other_headers, other = await world.owner("other@example.com")
    token = await world.token(other_headers, other["id"])
    await world.tell(start_update(token))
    await world.tell(button_update(f"connect:{token}"))
    assert telegram.said[-1]["text"] == IN_USE
    [acct] = await world.accounts()
    assert str(acct["workspace_id"]) == ws["id"]


async def test_changed_rights_and_removal_in_telegram(world: World, telegram: FakeTelegram) -> None:
    headers, ws = await world.owner()
    await world.connect(headers, ws["id"])
    await world.tell(connection_update(id="conn_maple_2", rights={"can_read_messages": True}))
    [acct] = await world.accounts()
    assert (acct["app_scoped_id"], acct["scopes"]) == ("conn_maple_2", ["can_read_messages"])

    await world.tell(connection_update(enabled=False))  # late, for the older connection
    assert (await world.accounts())[0]["status"] == "active"
    await world.tell(connection_update(id="conn_maple_2", enabled=False))
    [acct] = await world.accounts()
    assert (acct["status"], acct["access_token_enc"]) == ("disconnected", None)


async def test_a_members_disconnect_and_reconnect(world: World, telegram: FakeTelegram) -> None:
    headers, ws = await world.owner()
    await world.connect(headers, ws["id"])
    [acct] = await world.accounts()
    url = f"/v1/w/{ws['id']}/social-accounts/{acct['id']}"
    assert (await world.client.delete(url, headers=headers)).status_code == 204
    await world.tell(business_message(text="Anyone there?"))
    assert await world.rows("SELECT id FROM messages") == []

    telegram.known[CONNECTION_ID] = connection()  # the bot is still there in Telegram
    token = await world.token(headers, ws["id"])
    await world.tell(start_update(token))
    await world.tell(button_update(f"connect:{token}"))
    assert [a["status"] for a in await world.accounts()] == ["active"]


# ---------------------------------------------------------------- messages


async def test_messages_reach_the_inbox(world: World, telegram: FakeTelegram) -> None:
    headers, ws = await world.owner()
    await world.connect(headers, ws["id"])
    now = int(datetime.now(UTC).timestamp())
    await world.tell(business_message(text="Is it open?", date=now))
    inbox = f"/v1/w/{ws['id']}/conversations"
    [conv] = (await world.client.get(inbox, headers=headers)).json()["items"]
    assert (conv["platform"], conv["contact"]["display_name"], conv["contact"]["username"]) == (
        "telegram",
        "Priya Shah",
        "priya",
    )

    # The owner answers in Telegram itself, then the customer edits and deletes their message.
    await world.tell(business_message(text="Yes!", sender=BUSINESS, message_id=12, date=now + 1))
    edited = business_message(text="Is it open today?", date=now, edit_date=now + 2)
    edited["edited_business_message"] = edited.pop("business_message")
    await world.tell(edited)
    rows = await world.rows("SELECT direction, source, text FROM messages ORDER BY direction")
    assert [(r["direction"], r["source"], r["text"]) for r in rows] == [
        ("inbound", "customer", "Is it open today?"),
        ("outbound", "native_app", "Yes!"),
    ]
    await world.tell(
        {
            "update_id": 1,
            "deleted_business_messages": {
                "business_connection_id": CONNECTION_ID,
                "chat": {"id": CUSTOMER["id"], "type": "private"},
                "message_ids": [11],
            },
        }
    )
    [gone] = await world.rows("SELECT text FROM messages WHERE deleted_at IS NOT NULL")
    assert gone["text"] is None


async def test_a_reply_goes_out_in_the_businesss_name_within_24_hours(
    world: World, telegram: FakeTelegram, monkeypatch: pytest.MonkeyPatch
) -> None:
    use_app_runtime(world.app, monkeypatch)
    headers, ws = await world.owner()
    await world.connect(headers, ws["id"])
    await world.tell(business_message(text="Is it open?", date=int(datetime.now(UTC).timestamp())))
    base = f"/v1/w/{ws['id']}/conversations"
    [conv] = (await world.client.get(base, headers=headers)).json()["items"]
    client_id = str(uuid.uuid4())

    async def post() -> httpx.Response:
        return await world.client.post(
            f"{base}/{conv['id']}/messages",
            json={"client_id": client_id, "text": "Until 6"},
            headers={**headers, "Idempotency-Key": str(uuid.uuid4())},
        )

    queued = await post()
    assert queued.status_code == 202, queued.text
    await send_tasks.send_message(
        context(),
        message_id=queued.json()["id"],
        conversation_id=conv["id"],
        workspace_id=ws["id"],
    )
    sent = telegram.said[-1]
    assert (sent["business_connection_id"], sent["chat_id"], sent["text"]) == (
        CONNECTION_ID,
        CUSTOMER["id"],
        "Until 6",
    )
    [row] = await world.rows("SELECT status FROM messages WHERE direction = 'outbound'")
    assert row["status"] == "sent"

    async with world.engine.begin() as conn:
        await conn.execute(
            text("UPDATE conversations SET last_inbound_at = now() - interval '25 hours'")
        )
    client_id = str(uuid.uuid4())
    late = await post()
    assert (late.status_code, late.json()["code"]) == (409, "reply_window_closed")


class Sent:
    """A reply that went out through Telegram, and its address."""

    def __init__(self, world: World, headers: dict[str, str], url: str) -> None:
        self.world, self.headers, self.url = world, headers, url

    async def edit(self, words: str) -> httpx.Response:
        return await self.world.client.patch(self.url, json={"text": words}, headers=self.headers)

    async def unsend(self) -> httpx.Response:
        return await self.world.client.delete(self.url, headers=self.headers)


async def _replied(
    world: World, monkeypatch: pytest.MonkeyPatch, rights: dict[str, bool] | None = None
) -> Sent:
    use_app_runtime(world.app, monkeypatch)
    headers, ws = await world.owner()
    await world.connect(headers, ws["id"])
    if rights is not None:
        await world.tell(connection_update(rights=rights))
    await world.tell(business_message(text="Is it open?", date=int(datetime.now(UTC).timestamp())))
    base = f"/v1/w/{ws['id']}/conversations"
    [conv] = (await world.client.get(base, headers=headers)).json()["items"]
    queued = await world.client.post(
        f"{base}/{conv['id']}/messages",
        json={"client_id": str(uuid.uuid4()), "text": "Until 6"},
        headers={**headers, "Idempotency-Key": str(uuid.uuid4())},
    )
    await send_tasks.send_message(
        context(),
        message_id=queued.json()["id"],
        conversation_id=conv["id"],
        workspace_id=ws["id"],
    )
    return Sent(world, headers, f"{base}/{conv['id']}/messages/{queued.json()['id']}")


ALL_RIGHTS = {"can_reply": True, "can_read_messages": True, "can_delete_sent_messages": True}


async def test_a_sent_reply_is_edited_then_unsent(
    world: World, telegram: FakeTelegram, monkeypatch: pytest.MonkeyPatch
) -> None:
    sent = await _replied(world, monkeypatch, ALL_RIGHTS)
    [row] = await world.rows("SELECT platform_message_id FROM messages WHERE text = 'Until 6'")
    telegram_id = int(row["platform_message_id"].rpartition(":")[2])

    edited = await sent.edit("Until 7")
    assert edited.status_code == 200, edited.text
    assert (edited.json()["text"], bool(edited.json()["edited_at"])) == ("Until 7", True)
    assert telegram.calls[-1] == (
        "editMessageText",
        {
            "business_connection_id": CONNECTION_ID,
            "chat_id": CUSTOMER["id"],
            "message_id": telegram_id,
            "text": "Until 7",
        },
    )
    [conv] = await world.rows("SELECT last_message_preview FROM conversations")
    assert "Until 7" in conv["last_message_preview"]
    before = len(telegram.calls)
    assert (await sent.edit("Until 7")).status_code == 200  # nothing to change
    assert len(telegram.calls) == before

    unsent = await sent.unsend()
    assert unsent.status_code == 200, unsent.text
    assert (unsent.json()["text"], bool(unsent.json()["deleted_at"])) == (None, True)
    assert telegram.calls[-1] == (
        "deleteBusinessMessages",
        {"business_connection_id": CONNECTION_ID, "message_ids": [telegram_id]},
    )
    assert (await sent.unsend()).status_code == 200
    assert (await sent.edit("Back?")).status_code == 422
    assert len(telegram.calls) == before + 1
    audited = await world.rows(
        "SELECT action FROM audit_events WHERE action IN ('message.edited', 'message.unsent')"
        " ORDER BY created_at"
    )
    assert [a["action"] for a in audited] == ["message.edited", "message.unsent"]


async def test_what_cannot_be_changed(
    world: World, telegram: FakeTelegram, monkeypatch: pytest.MonkeyPatch
) -> None:
    sent = await _replied(world, monkeypatch)  # without Delete Sent Messages
    refused = await sent.unsend()
    assert (refused.status_code, refused.json()["code"]) == (409, "capability_unavailable")

    telegram.refuse["editMessageText"] = "Bad Request: message can't be edited"
    assert (await sent.edit("Until 7")).status_code >= 400
    [row] = await world.rows("SELECT text, edited_at FROM messages WHERE direction = 'outbound'")
    assert (row["text"], row["edited_at"]) == ("Until 6", None)  # Telegram said no: unchanged
    telegram.refuse.clear()
    asked = len(telegram.calls)

    [theirs] = await world.rows("SELECT id FROM messages WHERE direction = 'inbound'")
    other = Sent(world, sent.headers, f"{sent.url.rpartition('/')[0]}/{theirs['id']}")
    assert (await other.edit("Hacked")).status_code == 422
    async with world.engine.begin() as conn:
        await conn.execute(
            text("UPDATE conversations SET last_inbound_at = now() - interval '25 hours'")
        )
    late = await sent.edit("Until 7")
    assert (late.status_code, late.json()["code"]) == (409, "reply_window_closed")
    async with world.engine.begin() as conn:
        await conn.execute(text("UPDATE messages SET source = 'native_app' WHERE text = 'Until 6'"))
    assert (await sent.edit("Until 7")).status_code == 422  # written in Telegram itself
    assert len(telegram.calls) == asked  # Telegram was never asked for these


async def test_a_customers_picture_is_copied_to_our_storage(
    world: World, telegram: FakeTelegram
) -> None:
    """The address of a Telegram file holds the bot's token, so it is never stored or shown."""
    headers, ws = await world.owner()
    await world.connect(headers, ws["id"])
    await world.tell(business_message(text="Hi"))
    [acct] = await world.accounts()
    [contact] = await world.rows("SELECT id, display_name FROM contacts")
    settings = world.app.state.settings.model_copy(
        update={
            "cloudinary_cloud_name": "demo",
            "cloudinary_api_key": "123",
            "cloudinary_api_secret": SecretStr("shh"),
        }
    )
    stored = "https://res.cloudinary.com/demo/image/upload/v1/ws/x/inbound/contacts/y.jpg"
    telegram.router.get(f"https://api.telegram.org/file/bot{TOKEN}/profile_photos/file_1.jpg").mock(
        return_value=httpx.Response(200, content=b"jpg", headers={"content-type": "image/jpeg"})
    )
    upload = telegram.router.post("https://api.cloudinary.com/v1_1/demo/image/upload").mock(
        return_value=httpx.Response(
            200,
            json={
                "public_id": "y",
                "resource_type": "image",
                "format": "jpg",
                "secure_url": stored,
                "bytes": 3,
            },
        )
    )
    telegram.photo = {"small_file_id": "small1", "big_file_id": "big1"}

    async def refresh() -> dict[str, Any]:
        async for key in world.app.state.redis.scan_iter("*profile*"):
            await world.app.state.redis.delete(key)
        async with world.engine.begin() as conn:
            await conn.execute(text("UPDATE contacts SET profile_fetched_at = NULL"))
        await refresh_contact_profile(
            world.app.state.sessionmaker,
            world.app.state.redis,
            deps_from(world.app.state.http, settings),
            workspace_id=uuid.UUID(ws["id"]),
            contact_id=contact["id"],
        )
        [row] = await world.rows("SELECT display_name, username, profile_picture_url FROM contacts")
        return row

    row = await refresh()
    assert row == {
        "display_name": "Priya Shah",
        "username": "priya",
        "profile_picture_url": stored,
    }
    name = picture_id(uuid.UUID(ws["id"]), acct["id"], str(CUSTOMER["id"]))
    assert name.rpartition("/")[2].encode() in upload.calls.last.request.content
    assert not any(TOKEN in str(value) for value in row.values())

    telegram.refuse["getFile"] = "Bad Request: file is too big"
    assert (await refresh())["display_name"] == "Priya Shah"  # a refusal costs nothing else


async def test_a_keyword_automation_and_a_pressed_option(
    world: World, telegram: FakeTelegram
) -> None:
    headers, ws = await world.owner()
    await world.connect(headers, ws["id"])
    [acct] = await world.accounts()
    deps = deps_from(world.app.state.http, world.app.state.settings)
    runner = automations.World(
        world.engine, world.app.state.redis, deps, uuid.UUID(ws["id"]), acct["id"]
    )
    automation_id = await make_automation(
        world.engine, workspace_id=ws["id"], account_id=acct["id"], message_text=None
    )
    await save_flow(runner, automation_id, two_branch(), version=1)

    async def deliver() -> dict[str, Any]:
        [newest] = await world.rows(
            "SELECT id FROM messages WHERE direction = 'outbound'"
            " ORDER BY occurred_at DESC, created_at DESC LIMIT 1"
        )
        assert await runner.send(newest["id"]) is Delivery.SENT
        return telegram.said[-1]

    now = int(datetime.now(UTC).timestamp())
    await world.tell(business_message(text="link please", date=now))
    [dm] = await world.rows("SELECT id FROM messages WHERE text = 'link please'")
    assert await runner.run("dm", dm["id"]) is Outcome.FIRED
    asked = await deliver()
    assert asked["reply_markup"]["inline_keyboard"] == [
        [{"text": "Catalogue", "callback_data": "0"}],
        [{"text": "Prices", "callback_data": "1"}],
    ]

    message_id = len(telegram.said)
    await world.tell(tap_update(message_id, "7"))  # no such option
    await world.tell(tap_update(message_id, "1", sender=BUSINESS))  # the business's own press
    await world.tell(tap_update(message_id, "1"))
    [tap] = await world.rows("SELECT * FROM messages WHERE text = 'Prices'")
    run = await runner.run_row()
    assert tap["quick_reply_payload"] == f"shf:{run['id']}:hello:1"
    assert await runner.run("dm", tap["id"]) is Outcome.ANSWERED
    assert await runner.run("flow", run["id"]) is Outcome.FIRED
    assert (await deliver())["text"] == "Prices start at 499."


async def test_the_plans_accounts_are_a_limit(world: World, telegram: FakeTelegram) -> None:
    """Another account took the last place after the link was made: the bot says so."""
    headers, ws = await world.owner()
    token = await world.token(headers, ws["id"])
    await world.tell(start_update(token))
    await world.tell(button_update(f"connect:{token}"))
    await make_account(world.engine, ws["id"], platform="telegram", platform_account_id="5005")
    await world.tell(connection_update())
    assert [a["platform_account_id"] for a in await world.accounts()] == ["5005"]
    assert "Telegram" in telegram.said[-1]["text"]
    assert not telegram.said[-1]["text"].startswith("Connected")
    assert (await world.start(headers, ws["id"])).status_code == 402


async def test_chats_of_a_business_that_is_not_connected_are_never_stored(world: World) -> None:
    await world.tell(business_message(text="private", connection_id="conn_stranger"))
    assert await world.rows("SELECT id FROM webhook_events") == []


async def test_a_wrong_secret_is_refused(world: World) -> None:
    for headers in ({}, {"X-Telegram-Bot-Api-Secret-Token": "nope"}):
        response = await world.client.post(
            "/webhooks/telegram", json=start_update(None), headers=headers
        )
        assert response.status_code == 401
    assert await world.rows("SELECT id FROM webhook_events") == []


async def test_sandbox_chats(world: World) -> None:
    headers, ws = await world.owner()
    base = f"/v1/w/{ws['id']}/dev/sandbox"
    made = await world.client.post(
        f"{base}/accounts", json={"platform": "telegram"}, headers=headers
    )
    assert made.status_code == 201, made.text
    body = {"account_id": made.json()["id"], "kind": "dm", "text": "Hello", "from_id": "777"}
    sent = await world.client.post(f"{base}/inbound", json=body, headers=headers)
    assert sent.json() == {"stored": 1}
    [event] = await world.rows("SELECT id FROM webhook_events")
    await process_event(world.app.state.sessionmaker, uuid.UUID(str(event["id"])))
    assert [r["text"] for r in await world.rows("SELECT text FROM messages")] == ["Hello"]
