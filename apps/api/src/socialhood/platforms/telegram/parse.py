"""A stored event of a business's Telegram chats -> typed inbound events (TR-PL-12, C-239).

Pure: no I/O and no clock. A private chat's id is the customer's user id, so a message is the
business's own (an echo) when somebody else sent it. A message id is only unique inside its chat:
ours is ``<chat>:<message>`` (``message_ref``).
"""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any

from socialhood.platforms.events import (
    InboundEvent,
    InboundMediaRef,
    InboundMessage,
    MessageDeleted,
    MessageEdit,
    Unsupported,
)
from socialhood.platforms.telegram.webhooks import DELETE, EDIT, _dict

Content = tuple[str, str | None, tuple[InboundMediaRef, ...]]
# Telegram's field -> (message kind, attachment kind). An animation also has a ``document``, so it
# is looked for first.
FILES: tuple[tuple[str, str, Any], ...] = (
    ("animation", "video", "video"),
    ("video", "video", "video"),
    ("video_note", "video", "video"),
    ("voice", "audio", "audio"),
    ("audio", "audio", "audio"),
    ("document", "file", "file"),
)


def message_ref(chat_id: Any, message_id: Any) -> str:
    return f"{chat_id}:{message_id}"


def _time(value: Any) -> datetime:
    try:
        return datetime.fromtimestamp(int(value), UTC)
    except (TypeError, ValueError, OverflowError, OSError):
        return datetime(1970, 1, 1, tzinfo=UTC)


def _name(person: dict[str, Any]) -> str | None:
    parts = (person.get("first_name"), person.get("last_name"))
    return " ".join(str(p) for p in parts if p) or None


def _content(message: dict[str, Any]) -> Content:
    """(kind, text, attachments)."""
    if message.get("text"):
        return "text", str(message["text"]), ()
    caption = str(message["caption"]) if message.get("caption") else None
    if photos := message.get("photo"):
        biggest = _dict(photos[-1])  # sizes come smallest first
        return "image", caption, (InboundMediaRef(kind="image", media_id=biggest.get("file_id")),)
    if sticker := _dict(message.get("sticker")):
        moving = sticker.get("is_animated") or sticker.get("is_video")
        still = _dict(sticker.get("thumbnail")) if moving else sticker  # we show still images
        if still.get("file_id"):
            return "sticker", None, (InboundMediaRef(kind="sticker", media_id=still["file_id"]),)
        return "text", str(sticker.get("emoji") or "Sticker"), ()
    for field, kind, attachment in FILES:
        if file := _dict(message.get(field)):
            ref = InboundMediaRef(
                kind=attachment,
                media_id=file.get("file_id"),
                mime_type=file.get("mime_type"),
                filename=file.get("file_name"),
            )
            return kind, caption, (ref,)
    if place := _dict(message.get("location")):
        venue = _dict(message.get("venue"))
        lines = [str(venue[k]) for k in ("title", "address") if venue.get(k)]
        lines.append(f"https://maps.google.com/?q={place.get('latitude')},{place.get('longitude')}")
        return "location", "\n".join(lines), ()
    if contact := _dict(message.get("contact")):
        lines = [_name(contact) or "Contact", str(contact.get("phone_number") or "")]
        return "text", "\n".join(line for line in lines if line), ()
    return "unsupported", None, ()


def parse_tap(payload: dict[str, Any], title: str, quick_reply: str) -> InboundMessage:
    """A pressed option, as the message the customer would have typed."""
    query = payload["query"]
    chat = query["message"]["chat"]
    return InboundMessage(
        account_ref=str(query["message"]["business_connection_id"]),
        occurred_at=_time(payload.get("at")),
        contact_ref=str(chat["id"]),
        contact_name=_name(chat),
        contact_username=chat.get("username"),
        platform_message_id=message_ref(chat["id"], f"tap{query['id']}"),
        kind="text",
        text=title,
        quick_reply_payload=quick_reply,
    )


def parse_event(payload: dict[str, Any]) -> list[InboundEvent]:
    kind = payload.get("kind")
    if kind == DELETE:
        deleted = _dict(payload.get("deleted"))
        chat_id = _dict(deleted.get("chat")).get("id")
        return [
            MessageDeleted(
                account_ref=str(deleted.get("business_connection_id") or ""),
                occurred_at=_time(payload.get("at")),
                platform_message_id=message_ref(chat_id, message_id),
            )
            for message_id in deleted.get("message_ids") or []
        ]
    message = _dict(payload.get("message"))
    account_ref = str(message.get("business_connection_id") or "")
    chat = _dict(message.get("chat"))
    chat_id, message_id = chat.get("id"), message.get("message_id")
    at = _time(message.get("edit_date") if kind == EDIT else message.get("date"))
    if chat_id is None or message_id is None or chat.get("type") != "private":
        return [Unsupported(account_ref=account_ref, occurred_at=at, reason="not a private chat")]
    message_kind, text, attachments = _content(message)
    ref = message_ref(chat_id, message_id)
    if kind == EDIT:
        if text is None:
            return [Unsupported(account_ref=account_ref, occurred_at=at, reason="edit of a file")]
        return [
            MessageEdit(account_ref=account_ref, occurred_at=at, platform_message_id=ref, text=text)
        ]
    replied = _dict(message.get("reply_to_message")).get("message_id")
    return [
        InboundMessage(
            account_ref=account_ref,
            occurred_at=at,
            contact_ref=str(chat_id),
            contact_name=_name(chat),
            contact_username=chat.get("username"),
            platform_message_id=ref,
            kind=message_kind,
            text=text,
            attachments=attachments,
            reply_to_id=message_ref(chat_id, replied) if replied else None,
            is_echo=_dict(message.get("from")).get("id") != chat_id,
        )
    ]
