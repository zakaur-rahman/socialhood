"""A fake Telegram Bot API for respx, and the updates the bot would get (C-239)."""

from __future__ import annotations

import itertools
import json
from collections.abc import Iterator
from dataclasses import dataclass, field
from typing import Any

import httpx
import pytest
import respx
from pydantic import SecretStr

from socialhood.settings import Settings

TOKEN = "123456789:FAKEfakeFAKEfakeFAKEfakeFAKEfake-12"
CONNECTION_ID = "conn_maple_1"
BUSINESS = {"id": 4001, "is_bot": False, "first_name": "Maple", "username": "maplebakery"}
CUSTOMER = {
    "id": 9001,
    "is_bot": False,
    "first_name": "Priya",
    "last_name": "Shah",
    "username": "priya",
}
_updates = itertools.count(1000)


def with_telegram(settings: Settings, workspaces: str = "*") -> Settings:
    return settings.model_copy(
        update={"telegram_bot_token": SecretStr(TOKEN), "telegram_workspaces": workspaces}
    )


def business_message(
    *,
    sender: dict[str, Any] = CUSTOMER,
    chat: dict[str, Any] = CUSTOMER,
    connection_id: str = CONNECTION_ID,
    **content: Any,
) -> dict[str, Any]:
    return {
        "update_id": next(_updates),
        "business_message": {
            "business_connection_id": connection_id,
            "message_id": 11,
            "date": 1_766_700_000,
            "from": sender,
            "chat": {**chat, "type": "private"},
            **content,
        },
    }


def connection(
    *, id: str = CONNECTION_ID, enabled: bool = True, rights: dict[str, bool] | None = None
) -> dict[str, Any]:
    given = {"can_reply": True, "can_read_messages": True} if rights is None else rights
    return {
        "id": id,
        "user": BUSINESS,
        "user_chat_id": BUSINESS["id"],
        "date": 1_766_700_000,
        "rights": given,
        "is_enabled": enabled,
    }


def connection_update(**change: Any) -> dict[str, Any]:
    return {"update_id": next(_updates), "business_connection": connection(**change)}


def start_update(token: str | None) -> dict[str, Any]:
    text = f"/start {token}" if token else "/start"
    chat = {"id": BUSINESS["id"], "type": "private"}
    return {
        "update_id": next(_updates),
        "message": {"message_id": 1, "chat": chat, "from": BUSINESS, "text": text},
    }


def button_update(data: str) -> dict[str, Any]:
    query = {"id": "q1", "from": BUSINESS, "data": data}
    return {"update_id": next(_updates), "callback_query": query}


def tap_update(message_id: int, data: str, *, sender: dict[str, Any] = CUSTOMER) -> dict[str, Any]:
    """An option pressed under one of the business's messages in the customer's chat."""
    pressed = {
        "message_id": message_id,
        "business_connection_id": CONNECTION_ID,
        "from": BUSINESS,
        "chat": {**CUSTOMER, "type": "private"},
        "date": 1_766_700_000,
    }
    update_id = next(_updates)
    query = {"id": f"77{update_id}", "from": sender, "message": pressed, "data": data}
    return {"update_id": update_id, "callback_query": query}


@dataclass
class FakeTelegram:
    """``said`` is what the bot wrote; ``known`` what getBusinessConnection finds."""

    router: respx.MockRouter
    said: list[dict[str, Any]] = field(default_factory=list)
    known: dict[str, dict[str, Any]] = field(default_factory=dict)
    business_mode: bool = True
    calls: list[tuple[str, dict[str, Any]]] = field(default_factory=list)
    photo: dict[str, str] | None = None  # the customer's profile picture, as getChat gives it
    refuse: dict[str, str] = field(default_factory=dict)  # method -> why Telegram refuses it

    def answer(self, request: httpx.Request) -> httpx.Response:
        method = request.url.path.rsplit("/", 1)[-1]
        params = json.loads(request.content or b"{}")
        result: Any = True
        self.calls.append((method, params))
        if method in self.refuse:
            why = {"ok": False, "description": self.refuse[method]}
            return httpx.Response(400, json=why)
        if method == "getMe":
            result = {
                "id": 1,
                "username": "amplychat_bot",
                "can_connect_to_business": self.business_mode,
            }
        elif method == "sendMessage":
            self.said.append(params)
            result = {"message_id": len(self.said)}
        elif method == "getBusinessConnection":
            result = self.known.get(params["business_connection_id"])
            if result is None:
                return httpx.Response(400, json={"ok": False, "description": "Bad Request"})
        elif method == "getChat":
            result = {"id": params["chat_id"], "type": "private"}
            if self.photo:
                result["photo"] = self.photo
        elif method == "getFile":
            result = {"file_id": params["file_id"], "file_path": "profile_photos/file_1.jpg"}
        return httpx.Response(200, json={"ok": True, "result": result})


@pytest.fixture
def telegram() -> Iterator[FakeTelegram]:
    with respx.mock(assert_all_called=False, assert_all_mocked=False) as router:
        fake = FakeTelegram(router)
        router.post(url__startswith=f"https://api.telegram.org/bot{TOKEN}/").mock(
            side_effect=fake.answer
        )
        yield fake
