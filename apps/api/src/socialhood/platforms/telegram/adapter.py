"""Telegram adapter (TR-PL-01, TR-PL-11; C-239): a business's private chats, answered through
Amplychat's one bot with the business's connection id, so replies carry the business's own name.

``platform_account_id`` is the business's Telegram user id, ``app_scoped_id`` the connection id
events arrive under, and the stored credential the same connection id (encrypted; gone on
disconnect). ``scopes`` are the rights the business gave the bot. No posts, comments or history:
those answers are the website chat's.
"""

from __future__ import annotations

from typing import Any

from socialhood.models.connections import SocialAccount
from socialhood.platforms.base import (
    ContactProfile,
    MediaDownload,
    OutboundMessage,
    SendResult,
    TokenGrant,
)
from socialhood.platforms.capabilities import Capability
from socialhood.platforms.errors import PlatformError
from socialhood.platforms.events import InboundMediaRef
from socialhood.platforms.telegram.client import BotApi
from socialhood.platforms.telegram.parse import message_ref
from socialhood.platforms.web.adapter import WebAdapter

CAN_REPLY = "can_reply"
CAN_READ = "can_read_messages"
CAN_UNSEND = "can_delete_sent_messages"
# Attachment type -> (method, the parameter that takes the file's address)
SEND_METHODS = {
    "image": ("sendPhoto", "photo"),
    "video": ("sendVideo", "video"),
    "audio": ("sendAudio", "audio"),
    "file": ("sendDocument", "document"),
}


def capabilities(scopes: list[str] | None) -> frozenset[Capability]:
    found: set[Capability] = set()
    if CAN_REPLY in (scopes or []):
        found |= {Capability.DM_SEND, Capability.DM_ATTACHMENTS, Capability.EDIT_SENT}
    if CAN_READ in (scopes or []):
        found.add(Capability.READ_RECEIPTS)
    if CAN_UNSEND in (scopes or []):
        found.add(Capability.UNSEND)
    return frozenset(found)


def _message_id(ref: str | None) -> int | None:
    """Telegram's id in one of our message ids; None for a tapped button, which has none."""
    last = (ref or "").rpartition(":")[2]
    return int(last) if last.isdecimal() else None


def outbound(message: OutboundMessage) -> tuple[str, dict[str, Any]]:
    """The method and its content for one send: text or one attachment."""
    if message.attachment is not None and message.attachment.type in SEND_METHODS:
        method, field = SEND_METHODS[message.attachment.type]
        return method, {field: message.attachment.url, "caption": message.text}
    if message.text and message.attachment is None:
        rows: list[list[dict[str, str]]] = [
            [{"text": b.title, "url": b.url}] for b in message.buttons
        ]
        # A tap comes back with the option's place; what it stands for is on our stored message
        # (services/webhook_handlers/telegram), because Telegram allows only 64 bytes here.
        rows += [
            [{"text": reply.title, "callback_data": str(place)}]
            for place, reply in enumerate(message.quick_replies)
        ]
        markup = {"reply_markup": {"inline_keyboard": rows}} if rows else {}
        return "sendMessage", {"text": message.text, **markup}
    raise PlatformError("platform_rejected", message="Telegram can't send this message")


class TelegramAdapter(WebAdapter):
    platform = "telegram"

    def capabilities_for(self, acct: SocialAccount) -> frozenset[Capability]:
        return capabilities(acct.scopes)

    def _connection(self, acct: SocialAccount) -> str:
        if not acct.access_token_enc:
            raise PlatformError("account_needs_reconnect", message="No connection stored")
        return self.deps.cipher.decrypt(acct.access_token_enc)

    def _api(self) -> BotApi:
        return BotApi(self.deps.http, self.deps.settings)

    async def refresh_token(self, acct: SocialAccount) -> TokenGrant:
        raise PlatformError("account_needs_reconnect", message="A connection has no refresh")

    async def fetch_contact_profile(
        self, acct: SocialAccount, platform_user_id: str
    ) -> ContactProfile | None:
        """Only the picture: the name and username arrive with each message. None in the answer
        when they have no picture or hide it."""
        chat = await self._api().call("getChat", chat_id=int(platform_user_id))
        photo = chat.get("photo") if isinstance(chat, dict) else None
        return ContactProfile(
            name=None,
            username=None,
            profile_picture_url=None,
            picture_media_id=photo.get("small_file_id") if isinstance(photo, dict) else None,
        )

    async def send_message(
        self, acct: SocialAccount, recipient_ref: str, message: OutboundMessage
    ) -> SendResult:
        method, content = outbound(message)
        quoted = _message_id(message.reply_to)
        sent = await self._api().call(
            method,
            business_connection_id=self._connection(acct),
            chat_id=int(recipient_ref),
            reply_parameters={"message_id": quoted} if quoted else None,
            **content,
        )
        sent_id = sent.get("message_id") if isinstance(sent, dict) else None
        return SendResult(message_ref(recipient_ref, sent_id) if sent_id else None)

    async def mark_read(
        self, acct: SocialAccount, recipient_ref: str, *, message_ref: str | None = None
    ) -> None:
        seen = _message_id(message_ref)
        if seen is None:
            return
        await self._api().call(
            "readBusinessMessage",
            business_connection_id=self._connection(acct),
            chat_id=int(recipient_ref),
            message_id=seen,
        )

    async def react(
        self,
        acct: SocialAccount,
        recipient_ref: str,
        platform_message_id: str,
        emoji: str | None,
    ) -> None:
        raise PlatformError(
            "reaction_not_supported", message="Telegram doesn't let apps react in these chats."
        )

    async def edit_message(
        self, acct: SocialAccount, recipient_ref: str, platform_message_id: str, text: str
    ) -> None:
        await self._api().call(
            "editMessageText",
            business_connection_id=self._connection(acct),
            chat_id=int(recipient_ref),
            message_id=_message_id(platform_message_id),
            text=text,
        )

    async def unsend_message(self, acct: SocialAccount, platform_message_id: str) -> None:
        await self._api().call(
            "deleteBusinessMessages",
            business_connection_id=self._connection(acct),
            message_ids=[_message_id(platform_message_id)],
        )

    async def show_typing(self, acct: SocialAccount, recipient_ref: str) -> None:
        """Telegram shows it for 5 seconds, or until our message arrives."""
        await self._api().call(
            "sendChatAction",
            business_connection_id=self._connection(acct),
            chat_id=int(recipient_ref),
            action="typing",
        )

    async def download_media(self, acct: SocialAccount, ref: InboundMediaRef) -> MediaDownload:
        if not ref.media_id:
            raise PlatformError("platform_rejected", message="No Telegram file id")
        return await self._api().download(ref.media_id)
