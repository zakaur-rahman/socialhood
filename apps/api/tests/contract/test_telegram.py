"""C-239: Telegram's updates as our events, and the Bot API calls the adapter makes."""

from __future__ import annotations

import json
from collections.abc import AsyncIterator
from typing import Any

import httpx
import pytest
import respx

from socialhood.models.connections import SocialAccount
from socialhood.observability.sentry import scrub_text
from socialhood.ops.cli import telegram_setup
from socialhood.platforms.base import OutboundAttachment, OutboundMessage
from socialhood.platforms.capabilities import Capability
from socialhood.platforms.deps import PlatformDeps
from socialhood.platforms.errors import PlatformError
from socialhood.platforms.events import (
    InboundEvent,
    InboundMediaRef,
    InboundMessage,
    MessageDeleted,
    MessageEdit,
)
from socialhood.platforms.registry import adapter_for
from socialhood.platforms.telegram.adapter import capabilities
from socialhood.platforms.telegram.client import webhook_secret
from socialhood.platforms.telegram.parse import parse_event
from socialhood.platforms.telegram.webhooks import split_update
from socialhood.security.crypto import TokenCipher, new_key
from socialhood.settings import AppEnv, Settings
from tests.support.telegram import BUSINESS, CONNECTION_ID, CUSTOMER, TOKEN, business_message

BOT = f"https://api.telegram.org/bot{TOKEN}"
SETTINGS = Settings(
    _env_file=None,
    app_env=AppEnv.TEST,
    database_url="postgresql+asyncpg://x/y",
    database_url_direct="postgresql://x/y",
    redis_url="redis://x",
    telegram_bot_token=TOKEN,
)
CHAT = CUSTOMER["id"]


def parsed(update: dict[str, Any]) -> list[InboundEvent]:
    event = split_update(update, now=1_766_700_000)
    assert event is not None
    return parse_event(json.loads(json.dumps(event.payload)))


# ---------------------------------------------------------------- updates


def test_a_customers_message_and_the_businesss_own() -> None:
    [event] = parsed(business_message(text="Is it open?", reply_to_message={"message_id": 7}))
    assert isinstance(event, InboundMessage)
    assert (event.contact_ref, event.contact_name, event.contact_username) == (
        str(CHAT),
        "Priya Shah",
        "priya",
    )
    assert (event.platform_message_id, event.reply_to_id) == (f"{CHAT}:11", f"{CHAT}:7")
    assert (event.account_ref, event.kind, event.text) == (CONNECTION_ID, "text", "Is it open?")
    assert event.is_echo is False

    [own] = parsed(business_message(text="Yes, until 6", sender=BUSINESS))
    assert isinstance(own, InboundMessage)
    assert (own.is_echo, own.contact_ref, own.contact_name) == (True, str(CHAT), "Priya Shah")


@pytest.mark.parametrize(
    ("content", "kind", "text", "attachment"),
    [
        ({"photo": [{"file_id": "s"}, {"file_id": "L"}], "caption": "Hi"}, "image", "Hi", "L"),
        ({"voice": {"file_id": "v", "mime_type": "audio/ogg"}}, "audio", None, "v"),
        ({"animation": {"file_id": "a"}, "document": {"file_id": "d"}}, "video", None, "a"),
        ({"document": {"file_id": "d", "file_name": "menu.pdf"}}, "file", None, "d"),
        ({"sticker": {"file_id": "st", "emoji": "👍"}}, "sticker", None, "st"),
        (
            {"sticker": {"file_id": "st", "is_animated": True, "thumbnail": {"file_id": "th"}}},
            "sticker",
            None,
            "th",
        ),
        ({"sticker": {"file_id": "st", "is_video": True, "emoji": "👍"}}, "text", "👍", None),
        (
            {"location": {"latitude": 1.5, "longitude": 2.5}, "venue": {"title": "Shop"}},
            "location",
            "Shop\nhttps://maps.google.com/?q=1.5,2.5",
            None,
        ),
        ({"poll": {"question": "?"}}, "unsupported", None, None),
    ],
)
def test_what_a_message_can_hold(
    content: dict[str, Any], kind: str, text: str | None, attachment: str | None
) -> None:
    [event] = parsed(business_message(**content))
    assert isinstance(event, InboundMessage)
    assert (event.kind, event.text) == (kind, text)
    assert [a.media_id for a in event.attachments] == ([attachment] if attachment else [])


def test_edits_and_deletes() -> None:
    edited = business_message(text="Is it open now?", edit_date=1_766_700_100)
    edited["edited_business_message"] = edited.pop("business_message")
    [edit] = parsed(edited)
    assert isinstance(edit, MessageEdit)
    assert (edit.platform_message_id, edit.text) == (f"{CHAT}:11", "Is it open now?")
    gone = parsed(
        {
            "update_id": 9,
            "deleted_business_messages": {
                "business_connection_id": CONNECTION_ID,
                "chat": {"id": CHAT, "type": "private"},
                "message_ids": [11, 12],
            },
        }
    )
    assert [e.platform_message_id for e in gone if isinstance(e, MessageDeleted)] == [
        f"{CHAT}:11",
        f"{CHAT}:12",
    ]


def test_login_codes_other_bots_and_groups_are_never_kept() -> None:
    service = {"id": 777000, "first_name": "Telegram"}
    other_bot = {"id": 55, "is_bot": True, "first_name": "Bank bot"}
    for sender in (service, other_bot):
        assert split_update(business_message(text="Code 12345", sender=sender, chat=sender)) is None
    group = {"id": -5, "type": "group"}
    assert split_update({"update_id": 1, "message": {"chat": group, "text": "/start x"}}) is None


def test_what_people_write_to_the_bot_itself_is_not_kept() -> None:
    chat = {"id": 1, "type": "private"}
    event = split_update(
        {"update_id": 1, "message": {"chat": chat, "from": {"id": 1}, "text": "my secret"}}
    )
    assert event is not None
    assert event.payload == {"kind": "start", "user_id": 1, "token": None}


# ---------------------------------------------------------------- the adapter


@pytest.fixture
async def http() -> AsyncIterator[httpx.AsyncClient]:
    async with httpx.AsyncClient() as client:
        yield client


@pytest.fixture
def cipher() -> TokenCipher:
    return TokenCipher([new_key()])


@pytest.fixture
def acct(cipher: TokenCipher) -> SocialAccount:
    return SocialAccount(
        platform="telegram",
        platform_account_id=str(BUSINESS["id"]),
        scopes=["can_read_messages", "can_reply"],
        access_token_enc=cipher.encrypt(CONNECTION_ID),
    )


@pytest.fixture
def adapter(http: httpx.AsyncClient, cipher: TokenCipher, acct: SocialAccount) -> Any:
    return adapter_for(acct, PlatformDeps(http=http, cipher=cipher, settings=SETTINGS))


def test_what_the_business_allowed_decides_what_we_can_do(
    adapter: Any, acct: SocialAccount
) -> None:
    assert adapter.capabilities_for(acct) == {
        Capability.DM_SEND,
        Capability.DM_ATTACHMENTS,
        Capability.READ_RECEIPTS,
        Capability.EDIT_SENT,
    }
    assert Capability.UNSEND in capabilities(["can_delete_sent_messages"])
    acct.scopes = []
    assert adapter.capabilities_for(acct) == frozenset()


@respx.mock
async def test_sends_go_out_through_the_businesss_connection(
    adapter: Any, acct: SocialAccount
) -> None:
    answer = httpx.Response(200, json={"ok": True, "result": {"message_id": 99}})
    text = respx.post(f"{BOT}/sendMessage").mock(return_value=answer)
    photo = respx.post(f"{BOT}/sendPhoto").mock(return_value=answer)
    sent = await adapter.send_message(
        acct, str(CHAT), OutboundMessage(text="Yes", reply_to=f"{CHAT}:11")
    )
    assert sent.platform_message_id == f"{CHAT}:99"
    assert json.loads(text.calls.last.request.content) == {
        "business_connection_id": CONNECTION_ID,
        "chat_id": CHAT,
        "text": "Yes",
        "reply_parameters": {"message_id": 11},
    }
    image = OutboundAttachment(type="image", url="https://files.test/cake.jpg")
    await adapter.send_message(acct, str(CHAT), OutboundMessage(attachment=image))
    assert json.loads(photo.calls.last.request.content)["photo"] == image.url


@pytest.mark.parametrize(
    ("status", "description", "code"),
    [
        (400, "Bad Request: BUSINESS_PEER_USAGE_MISSING", "reply_window_closed"),
        (400, "Bad Request: business connection not found", "account_needs_reconnect"),
        (403, "Forbidden: user is deactivated", "recipient_unavailable"),
        (400, "Bad Request: message is too long", "platform_rejected"),
        (429, "Too Many Requests: retry after 7", "platform_rate_limited"),
        (502, "Bad Gateway", "platform_unavailable"),
    ],
)
@respx.mock
async def test_refusals(
    adapter: Any, acct: SocialAccount, status: int, description: str, code: str
) -> None:
    body = {"ok": False, "description": description, "parameters": {"retry_after": 7}}
    respx.post(f"{BOT}/sendMessage").mock(return_value=httpx.Response(status, json=body))
    with pytest.raises(PlatformError) as refused:
        await adapter.send_message(acct, str(CHAT), OutboundMessage(text="Hi"))
    assert refused.value.code == code
    assert refused.value.retry_after_s == (7 if status == 429 else None)
    assert TOKEN not in str(refused.value)


@respx.mock
async def test_a_customers_file_is_fetched_by_its_id(adapter: Any, acct: SocialAccount) -> None:
    respx.post(f"{BOT}/getFile").mock(
        return_value=httpx.Response(200, json={"ok": True, "result": {"file_path": "photos/1.jpg"}})
    )
    respx.get(f"https://api.telegram.org/file/bot{TOKEN}/photos/1.jpg").mock(
        return_value=httpx.Response(200, content=b"jpg", headers={"content-type": "image/jpeg"})
    )
    got = await adapter.download_media(acct, InboundMediaRef(kind="image", media_id="L"))
    assert (got.content, got.mime_type) == (b"jpg", "image/jpeg")


def test_error_reports_never_carry_the_bot_token() -> None:
    assert TOKEN.split(":")[1] not in scrub_text(f"POST {BOT}/sendMessage failed")


@respx.mock
async def test_setup_points_the_bot_at_us(http: httpx.AsyncClient) -> None:
    ok = {"ok": True, "result": {"username": "amplychat_bot", "can_connect_to_business": False}}
    respx.post(f"{BOT}/getMe").mock(return_value=httpx.Response(200, json=ok))
    hook = respx.post(f"{BOT}/setWebhook").mock(return_value=httpx.Response(200, json=ok))
    report = await telegram_setup(http, SETTINGS)
    asked = json.loads(hook.calls.last.request.content)
    assert asked["url"].endswith("/webhooks/telegram")
    assert asked["secret_token"] == webhook_secret(SETTINGS)
    assert "callback_query" in asked["allowed_updates"]
    assert TOKEN not in " ".join(report.lines)
    assert report.lines[-1].startswith("NOT READY")
