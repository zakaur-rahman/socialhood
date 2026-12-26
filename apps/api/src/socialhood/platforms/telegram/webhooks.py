"""One Telegram update -> the event to store, or None (C-239; TR-WH-03, TR-WH-04).

Two kinds of chat reach the bot. In its own chat a business presses Start with a one-time token
and then Connect; only who pressed what is kept, never what else they typed. In a business's chats
the update names a ``business_connection_id``, which is what those events are routed by; the
connection's own updates are routed by the business's Telegram user id.
"""

from __future__ import annotations

import time
from typing import Any

from socialhood.platforms.events import RawEvent

START = "start"  # Start (or any other message) in the bot's own chat
BUTTON = "button"  # a button under one of the bot's messages
CONNECTION = "connection"
MESSAGE = "message"
EDIT = "edit"
DELETE = "delete"
TAP = "tap"  # the customer pressed an option under one of the business's messages
CHATS = frozenset({MESSAGE, EDIT, DELETE, TAP})  # events of a business's chats

# Telegram's own account: it writes login codes, which nobody else may hold.
SERVICE_CHAT = 777000


def _dict(value: Any) -> dict[str, Any]:
    return value if isinstance(value, dict) else {}


def _start_token(text: Any) -> str | None:
    """The token of "/start <token>"."""
    words = str(text or "").split()
    return words[1] if len(words) == 2 and words[0] == "/start" else None


def split_update(update: dict[str, Any], *, now: int | None = None) -> RawEvent | None:
    update_id = update.get("update_id")
    if not isinstance(update_id, int):
        return None

    def event(kind: str, ref: Any, payload: dict[str, object]) -> RawEvent:
        return RawEvent(f"tg:{update_id}", kind, str(ref), {"kind": kind, **payload})

    if message := _dict(update.get("message")):
        if _dict(message.get("chat")).get("type") != "private":
            return None  # someone added the bot to a group
        user = _dict(message.get("from")).get("id")
        return event(START, user, {"user_id": user, "token": _start_token(message.get("text"))})
    if query := _dict(update.get("callback_query")):
        user = _dict(query.get("from")).get("id")
        if connection_id := _dict(query.get("message")).get("business_connection_id"):
            if _dict(query["message"].get("chat")).get("id") != user:
                return None  # the business pressed its own button
            at = int(time.time()) if now is None else now
            return event(TAP, connection_id, {"query": query, "at": at})
        return event(
            BUTTON,
            user,
            {"user_id": user, "query_id": query.get("id"), "data": str(query.get("data") or "")},
        )
    if connection := _dict(update.get("business_connection")):
        return event(
            CONNECTION, _dict(connection.get("user")).get("id"), {"connection": connection}
        )
    for field, kind in (("business_message", MESSAGE), ("edited_business_message", EDIT)):
        if message := _dict(update.get(field)):
            chat = _dict(message.get("chat")).get("id")
            sender = _dict(message.get("from"))
            if chat == SERVICE_CHAT or (sender.get("is_bot") and sender.get("id") == chat):
                return None  # login codes, and chats with other bots
            return event(kind, message.get("business_connection_id"), {"message": message})
    if deleted := _dict(update.get("deleted_business_messages")):
        at = int(time.time()) if now is None else now  # Telegram doesn't say when
        return event(DELETE, deleted.get("business_connection_id"), {"deleted": deleted, "at": at})
    return None
