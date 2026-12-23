"""WhatsApp adapter for connected numbers (TR-PL-01, TR-PL-11, FR-INB-08, FR-INB-10).

The account is one phone number: platform_account_id is its phone_number_id and waba_id its
WhatsApp Business Account. Calls use the business token from Embedded Signup.
"""

from __future__ import annotations

from collections.abc import Sequence
from datetime import date, datetime
from typing import Any

from socialhood.models.connections import SocialAccount
from socialhood.observability.logging import get_logger
from socialhood.platforms.base import (
    AccountInsights,
    CollaboratorStatus,
    CommentPage,
    ContactProfile,
    ContainerMedia,
    ContainerStatus,
    IceBreaker,
    MediaCounts,
    MediaDownload,
    MediaInsights,
    OutboundAttachment,
    OutboundMessage,
    OutboundProducts,
    OutboundTemplate,
    PlatformMedia,
    PlatformThread,
    PublishExtras,
    PublishingQuota,
    SendResult,
    TokenGrant,
)
from socialhood.platforms.capabilities import Capability
from socialhood.platforms.deps import PlatformDeps
from socialhood.platforms.details import MediaDetails
from socialhood.platforms.errors import PlatformError
from socialhood.platforms.events import InboundMediaRef
from socialhood.platforms.whatsapp.graph import WhatsAppHttp
from socialhood.platforms.whatsapp.health import NumberHealth, parse_health
from socialhood.platforms.whatsapp.templates import MessageTemplate, parse_template

CAPABILITIES = frozenset(
    {
        Capability.DM_SEND,
        Capability.DM_ATTACHMENTS,
        Capability.READ_RECEIPTS,
        Capability.TEMPLATES,
    }
)

# Our attachment types -> WhatsApp message types. Documents carry a filename; audio no caption.
MEDIA_TYPES = {
    "image": "image",
    "video": "video",
    "audio": "audio",
    "file": "document",
    "sticker": "sticker",
}
NO_PUBLISHING = "WhatsApp numbers can't publish posts"
TEMPLATE_FIELDS = "name,language,status,category,components"
TEMPLATE_PAGE = 100
TEMPLATE_MAX_PAGES = 5

log = get_logger(__name__)


def _media(attachment: OutboundAttachment, caption: str | None) -> dict[str, Any]:
    kind = MEDIA_TYPES[attachment.type]
    media: dict[str, Any] = {"link": attachment.url}
    if caption:
        if kind in ("audio", "sticker"):
            raise PlatformError(
                "platform_rejected",
                message=f"WhatsApp {kind} messages can't carry text; send it separately",
            )
        media["caption"] = caption
    if kind == "document" and attachment.filename:
        media["filename"] = attachment.filename
    return {"type": kind, kind: media}


def _template(template: OutboundTemplate) -> dict[str, Any]:
    body: dict[str, Any] = {"name": template.name, "language": {"code": template.language}}
    if template.params:
        body["components"] = [
            {
                "type": "body",
                "parameters": [{"type": "text", "text": value} for value in template.params],
            }
        ]
    return {"type": "template", "template": body}


def _products(products: OutboundProducts, body: str | None) -> dict[str, Any]:
    """An ``interactive`` product or product_list message (Meta's documented shapes; unverified
    against a live number, C-121)."""
    interactive: dict[str, Any] = {"type": products.type}
    if products.type == "product_list":
        interactive["header"] = {"type": "text", "text": products.header or ""}
    if body:
        interactive["body"] = {"text": body}
    if products.footer:
        interactive["footer"] = {"text": products.footer}
    if products.type == "product":
        interactive["action"] = {
            "catalog_id": products.catalog_id,
            "product_retailer_id": products.retailer_id,
        }
    else:
        interactive["action"] = {
            "catalog_id": products.catalog_id,
            "sections": [
                {
                    "title": title,
                    "product_items": [{"product_retailer_id": rid} for rid in retailer_ids],
                }
                for title, retailer_ids in products.sections
            ],
        }
    return {"type": "interactive", "interactive": interactive}


def outbound_payload(to: str, message: OutboundMessage) -> dict[str, Any]:
    """The POST /{phone_number_id}/messages body for one send (text, one attachment, or a
    template). Text with an image, video or document goes as its caption."""
    if message.sticker is not None:
        raise PlatformError("platform_rejected", message="WhatsApp has no built-in stickers")
    if message.products is not None:
        content = _products(message.products, message.text)
    elif message.template is not None:
        content = _template(message.template)
    elif message.attachment is not None:
        content = _media(message.attachment, message.text)
    elif message.text:
        content = {"type": "text", "text": {"body": message.text, "preview_url": False}}
    else:
        raise PlatformError("platform_rejected", message="Nothing to send")
    if message.reply_to:  # GR-42: shown as a quote of that message
        content["context"] = {"message_id": message.reply_to}
    return {"messaging_product": "whatsapp", "recipient_type": "individual", "to": to, **content}


class WhatsAppAdapter:
    platform = "whatsapp"

    def __init__(self, deps: PlatformDeps) -> None:
        self.deps = deps
        self.wa = WhatsAppHttp(deps.http, deps.settings)

    def capabilities_for(self, acct: SocialAccount) -> frozenset[Capability]:
        return CAPABILITIES

    def _token(self, acct: SocialAccount) -> str:
        if not acct.access_token_enc:
            raise PlatformError("account_needs_reconnect", message="No token stored")
        return self.deps.cipher.decrypt(acct.access_token_enc)

    async def refresh_token(self, acct: SocialAccount) -> TokenGrant:
        """Embedded Signup's business token has no refresh call. It is stored without an expiry
        unless Meta sent one, so this only runs for a token Meta said will expire: ask for a new
        signup before it does (F-05)."""
        raise PlatformError(
            "account_needs_reconnect",
            message="WhatsApp business tokens can't be refreshed; connect the number again",
        )

    async def subscribe_webhooks(self, acct: SocialAccount) -> None:
        """Subscribe our app to the number's WhatsApp Business Account (FR-CON-02)."""
        if not acct.waba_id:
            raise PlatformError("platform_rejected", message="No WhatsApp Business Account stored")
        body = await self.wa.request(
            "POST",
            f"{acct.waba_id}/subscribed_apps",
            endpoint="waba.subscribed_apps",
            token=self._token(acct),
        )
        if not (isinstance(body, dict) and body.get("success")):
            raise PlatformError(
                "platform_rejected", message="WhatsApp did not confirm the subscription"
            )

    async def fetch_contact_profile(
        self, acct: SocialAccount, platform_user_id: str
    ) -> ContactProfile | None:
        """WhatsApp has no profile lookup: the name arrives with each message
        (contacts[].profile.name) and pictures are not available. Nothing to fetch."""
        return None

    async def send_message(
        self, acct: SocialAccount, recipient_ref: str, message: OutboundMessage
    ) -> SendResult:
        """Send to a wa_id. Meta accepting the send is not delivery: failures such as a closed
        window (131047) or an unreachable number (131026) arrive later as a failed status."""
        body = await self.wa.request(
            "POST",
            f"{acct.platform_account_id}/messages",
            endpoint="messages.send",
            token=self._token(acct),
            json=outbound_payload(recipient_ref, message),
        )
        messages = body.get("messages") if isinstance(body, dict) else None
        first = messages[0] if isinstance(messages, list) and messages else {}
        wamid = first.get("id") if isinstance(first, dict) else None
        return SendResult(str(wamid) if wamid else None)

    async def mark_read(
        self, acct: SocialAccount, recipient_ref: str, *, message_ref: str | None = None
    ) -> None:
        """Mark an inbound message (and everything before it) read. WhatsApp needs the message's
        wamid, not the contact: pass it as ``message_ref``, or as ``recipient_ref`` itself."""
        wamid = message_ref or (recipient_ref if recipient_ref.startswith("wamid.") else None)
        if wamid is None:
            log.info("whatsapp_mark_read_skipped", reason="no message id")
            return
        await self.wa.request(
            "POST",
            f"{acct.platform_account_id}/messages",
            endpoint="messages.read",
            token=self._token(acct),
            json={"messaging_product": "whatsapp", "status": "read", "message_id": wamid},
        )

    async def react(
        self,
        acct: SocialAccount,
        recipient_ref: str,
        platform_message_id: str,
        emoji: str | None,
    ) -> None:
        """A ``reaction`` message (GR-42); an empty emoji removes ours. Meta refuses a message
        older than 30 days (131009); the service checks the age first."""
        await self.wa.request(
            "POST",
            f"{acct.platform_account_id}/messages",
            endpoint="messages.react",
            token=self._token(acct),
            json={
                "messaging_product": "whatsapp",
                "recipient_type": "individual",
                "to": recipient_ref,
                "type": "reaction",
                "reaction": {"message_id": platform_message_id, "emoji": emoji or ""},
            },
        )

    async def download_media(self, acct: SocialAccount, ref: InboundMediaRef) -> MediaDownload:
        """Media id -> a URL valid for 5 minutes -> the bytes, both with the token. Call it right
        before storing the file (TR-MED-03)."""
        if not ref.media_id:
            raise PlatformError("platform_rejected", message="No WhatsApp media id")
        token = self._token(acct)
        body = await self.wa.request(
            "GET",
            ref.media_id,
            endpoint="media.url",
            token=token,
        )
        url = body.get("url") if isinstance(body, dict) else None
        if not url:
            raise PlatformError("platform_rejected", message="WhatsApp returned no media URL")
        download = await self.wa.download(str(url), token=token)
        return MediaDownload(download.content, download.mime_type or body.get("mime_type"))

    async def list_templates(self, acct: SocialAccount) -> list[MessageTemplate]:
        """Approved templates of the number's WhatsApp Business Account that the picker can
        send (see platforms/whatsapp/templates.py)."""
        if not acct.waba_id:
            raise PlatformError("platform_rejected", message="No WhatsApp Business Account stored")
        token = self._token(acct)
        found: list[MessageTemplate] = []
        after: str | None = None
        for _ in range(TEMPLATE_MAX_PAGES):
            params: dict[str, Any] = {"fields": TEMPLATE_FIELDS, "limit": TEMPLATE_PAGE}
            if after:
                params["after"] = after
            body = await self.wa.request(
                "GET",
                f"{acct.waba_id}/message_templates",
                endpoint="waba.message_templates",
                token=token,
                params=params,
            )
            if not isinstance(body, dict):
                break
            found.extend(t for t in map(parse_template, body.get("data") or []) if t)
            paging = body["paging"] if isinstance(body.get("paging"), dict) else {}
            cursors = paging["cursors"] if isinstance(paging.get("cursors"), dict) else {}
            after = cursors.get("after") if paging.get("next") else None
            if not after:
                break
        return sorted(found, key=lambda t: (t.name, t.language))

    async def get_number_health(self, acct: SocialAccount) -> NumberHealth:
        """The number's quality rating and messaging tier (GR-23 broadcasts pace themselves by
        them). *Unverified against a live number*: the fields are quality_rating and
        messaging_limit_tier (platforms/whatsapp/health.py)."""
        body = await self.wa.request(
            "GET",
            acct.platform_account_id,
            endpoint="phone_number.health",
            token=self._token(acct),
            params={"fields": "quality_rating,messaging_limit_tier"},
        )
        return parse_health(body)

    async def list_media(self, acct: SocialAccount, *, limit: int = 25) -> list[PlatformMedia]:
        return []  # WhatsApp numbers have no posts

    async def list_stories(self, acct: SocialAccount) -> list[PlatformMedia]:
        return []  # WhatsApp numbers have no stories

    async def set_ice_breakers(
        self, acct: SocialAccount, starters: Sequence[IceBreaker]
    ) -> list[IceBreaker]:
        raise PlatformError(
            "capability_unavailable", message="WhatsApp has no conversation starters"
        )

    async def get_media(self, acct: SocialAccount, media_ref: str) -> PlatformMedia | None:
        return None  # no posts, so no comments on them

    async def list_threads(self, acct: SocialAccount, *, limit: int = 20) -> list[PlatformThread]:
        return []  # no history API: the inbox fills as customers write (F-04)

    async def private_reply(
        self, acct: SocialAccount, comment_ref: str, message: OutboundMessage
    ) -> SendResult:
        raise PlatformError("capability_unavailable", message="WhatsApp has no comments")

    async def reply_to_comment(
        self, acct: SocialAccount, comment_ref: str, text: str
    ) -> str | None:
        raise PlatformError("capability_unavailable", message="WhatsApp has no comments")

    # ---- P6: WhatsApp numbers have no posts, comments or insights (TR-PL-11)

    async def list_comments(
        self, acct: SocialAccount, media_ref: str, *, cursor: str | None = None
    ) -> CommentPage:
        raise PlatformError("capability_unavailable", message="WhatsApp has no comments")

    async def hide_comment(self, acct: SocialAccount, comment_ref: str) -> None:
        raise PlatformError("capability_unavailable", message="WhatsApp has no comments")

    async def unhide_comment(self, acct: SocialAccount, comment_ref: str) -> None:
        raise PlatformError("capability_unavailable", message="WhatsApp has no comments")

    async def delete_comment(self, acct: SocialAccount, comment_ref: str) -> None:
        raise PlatformError("capability_unavailable", message="WhatsApp has no comments")

    async def get_media_counts(self, acct: SocialAccount, media_ref: str) -> MediaCounts | None:
        raise PlatformError("capability_unavailable", message="WhatsApp has no posts")

    async def get_media_insights(
        self, acct: SocialAccount, media_ref: str, *, media_type: str
    ) -> MediaInsights:
        raise PlatformError("capability_unavailable", message="WhatsApp has no posts")

    async def get_media_details(
        self,
        acct: SocialAccount,
        media_ref: str,
        *,
        media_type: str,
        posted_at: datetime,
        permalink: str | None = None,
    ) -> MediaDetails:
        raise PlatformError("capability_unavailable", message="WhatsApp has no posts")

    async def get_account_insights(
        self, acct: SocialAccount, day: date, *, tz: str = "UTC"
    ) -> AccountInsights:
        raise PlatformError("capability_unavailable", message="WhatsApp has no account insights")

    # ---- P7: WhatsApp numbers don't publish posts (TR-PL-11)

    async def get_publishing_quota(self, acct: SocialAccount) -> PublishingQuota:
        raise PlatformError("capability_unavailable", message=NO_PUBLISHING)

    async def create_image_container(
        self,
        acct: SocialAccount,
        *,
        image_url: str,
        caption: str,
        extras: PublishExtras | None = None,
    ) -> str:
        raise PlatformError("capability_unavailable", message=NO_PUBLISHING)

    async def create_reel_container(
        self,
        acct: SocialAccount,
        *,
        video_url: str,
        caption: str,
        share_to_feed: bool = True,
        page_reel: bool = False,
        extras: PublishExtras | None = None,
    ) -> str:
        raise PlatformError("capability_unavailable", message=NO_PUBLISHING)

    async def create_story_container(self, acct: SocialAccount, media: ContainerMedia) -> str:
        raise PlatformError("capability_unavailable", message=NO_PUBLISHING)

    async def create_carousel_item(self, acct: SocialAccount, media: ContainerMedia) -> str:
        raise PlatformError("capability_unavailable", message=NO_PUBLISHING)

    async def create_carousel_container(
        self,
        acct: SocialAccount,
        *,
        children: Sequence[str],
        caption: str,
        extras: PublishExtras | None = None,
    ) -> str:
        raise PlatformError("capability_unavailable", message=NO_PUBLISHING)

    async def list_collaborators(
        self, acct: SocialAccount, media_ref: str
    ) -> list[CollaboratorStatus]:
        return []

    async def get_container_status(
        self, acct: SocialAccount, container_ref: str
    ) -> ContainerStatus:
        raise PlatformError("capability_unavailable", message=NO_PUBLISHING)

    async def create_text_container(self, acct: SocialAccount) -> str:
        raise PlatformError("capability_unavailable", message=NO_PUBLISHING)

    async def publish_container(
        self, acct: SocialAccount, container_ref: str, *, caption: str = ""
    ) -> str:
        raise PlatformError("capability_unavailable", message=NO_PUBLISHING)

    async def get_published_media(
        self, acct: SocialAccount, media_ref: str, *, story: bool = False
    ) -> PlatformMedia | None:
        raise PlatformError("capability_unavailable", message=NO_PUBLISHING)

    async def find_published_media(
        self,
        acct: SocialAccount,
        container_ref: str,
        *,
        caption: str,
        published_after: datetime,
        story: bool = False,
    ) -> PlatformMedia | None:
        raise PlatformError("capability_unavailable", message=NO_PUBLISHING)

    async def post_comment(self, acct: SocialAccount, media_ref: str, text: str) -> str | None:
        raise PlatformError("capability_unavailable", message="WhatsApp has no comments")
