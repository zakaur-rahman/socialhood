"""What the sandbox adapter sent (TR-PL-07), and failures to inject into its sends.

The state lives in the process that sends (the worker, or a test). Two ways to make a send fail:
``fail_next(code)`` queues failures for the next sends (tests; ``kind`` limits one to DMs,
private replies or public comment replies), and a message whose text contains
``[sandbox:fail=<code>]`` fails with that code on every attempt, so end-to-end runs can trigger a
Failed bubble from the composer. ``delivery_unknown`` behaves like a timeout after the request
went out (TR-JOB-05).

Tap first and the follow nudge (FR-AUT-21, FR-AUT-22): quick replies are recorded with the
message; ``reject_quick_replies()`` makes Instagram-like refusals of any send or private reply
that carries them (to exercise the text-only fallback). ``set_follows(ref, value)`` sets what the
profile says about a contact following the account; without it a sandbox contact whose id
contains ``follower`` follows, one whose id contains ``unknown`` is unknown, and anyone else does
not follow, so the nudge can be seen in development.

A sandbox WhatsApp number (GR-23) lists approved templates and reads its quality and tier from
``set_number_health``; its sends, template sends included, are recorded here like any other.

Comment moderation (T6.2, T6.3): hides, unhides and deletes are recorded in ``MODERATION``;
``fail_next(code, kind="moderation")`` makes the next one fail. ``reset()`` also forgets comments
seeded with ``sandbox.comments.seed``, and everything sandbox publishing holds (containers,
published posts, first comments and injected publishing failures; ``sandbox.publishing``).
"""

from __future__ import annotations

import re
import secrets
from collections import deque
from dataclasses import dataclass
from typing import Literal

from socialhood.platforms.base import IceBreaker, OutboundMessage
from socialhood.platforms.errors import PlatformError
from socialhood.platforms.whatsapp.health import NumberHealth

DIRECTIVE = re.compile(r"\[sandbox:fail=([a-z_]+)\]")
KEEP = 200

SendKind = Literal[
    "send", "private_reply", "comment_reply", "moderation", "ice_breakers", "react", "change"
]
ModerationAction = Literal["hide", "unhide", "delete"]


@dataclass(frozen=True)
class SandboxSend:
    account_ref: str
    recipient_ref: str  # the contact; for a private reply, the comment
    message: OutboundMessage
    platform_message_id: str


@dataclass(frozen=True)
class SandboxCommentReply:
    account_ref: str
    comment_ref: str
    text: str
    platform_comment_id: str


@dataclass(frozen=True)
class SandboxReaction:
    account_ref: str
    recipient_ref: str
    platform_message_id: str
    emoji: str | None  # None: removed


@dataclass(frozen=True)
class SandboxModeration:
    account_ref: str
    comment_ref: str
    action: ModerationAction


SENT: deque[SandboxSend] = deque(maxlen=KEEP)
PRIVATE_REPLIES: deque[SandboxSend] = deque(maxlen=KEEP)
COMMENT_REPLIES: deque[SandboxCommentReply] = deque(maxlen=KEEP)
MODERATION: deque[SandboxModeration] = deque(maxlen=KEEP)
REACTIONS: deque[SandboxReaction] = deque(maxlen=KEEP)  # GR-42
SEEN: deque[tuple[str, str]] = deque(maxlen=KEEP)  # (account_ref, recipient_ref) marked seen
TYPING: deque[tuple[str, str]] = deque(maxlen=KEEP)  # (account_ref, recipient_ref) shown typing
CHANGES: deque[tuple[str, str | None]] = deque(maxlen=KEEP)  # (message id, new text; None: unsent)
_FAILURES: deque[tuple[SendKind | None, PlatformError]] = deque()
ICE_BREAKERS: dict[str, list[IceBreaker]] = {}  # account ref -> the starters last set (GR-11)
NUMBER_HEALTH: dict[str, NumberHealth] = {}  # WhatsApp account ref -> its quality and tier (GR-23)
FOLLOWS: dict[str, bool | None] = {}  # contact ref -> is_user_follow_business
_REJECT_QUICK_REPLIES: list[bool] = [False]


def set_follows(contact_ref: str, value: bool | None) -> None:
    FOLLOWS[contact_ref] = value


def follows(contact_ref: str) -> bool | None:
    if contact_ref in FOLLOWS:
        return FOLLOWS[contact_ref]
    if "unknown" in contact_ref:
        return None
    return "follower" in contact_ref


def set_number_health(account_ref: str, quality: str, tier: str | None = None) -> None:
    """What the sandbox WhatsApp number reports when read: green, yellow, red or unknown."""
    NUMBER_HEALTH[account_ref] = NumberHealth(quality, tier)


def reject_quick_replies(on: bool = True) -> None:
    _REJECT_QUICK_REPLIES[0] = on


def quick_reply_failure(message: OutboundMessage) -> PlatformError | None:
    """Instagram's refusal of quick replies, when switched on (the runtime then sends text)."""
    if not (_REJECT_QUICK_REPLIES[0] and message.quick_replies):
        return None
    return PlatformError(
        "platform_rejected",
        platform_code="100",
        message="Sandbox: quick replies are not supported here",
    )


def fail_next(
    code: str,
    *,
    times: int = 1,
    retry_after_s: float | None = None,
    kind: SendKind | None = None,
) -> None:
    for _ in range(times):
        _FAILURES.append((kind, _error(code, retry_after_s)))


def reset() -> None:
    from socialhood.platforms.sandbox import comments, publishing

    SENT.clear()
    PRIVATE_REPLIES.clear()
    COMMENT_REPLIES.clear()
    MODERATION.clear()
    REACTIONS.clear()
    SEEN.clear()
    TYPING.clear()
    CHANGES.clear()
    _FAILURES.clear()
    FOLLOWS.clear()
    ICE_BREAKERS.clear()
    NUMBER_HEALTH.clear()
    _REJECT_QUICK_REPLIES[0] = False
    comments.SEEDED.clear()
    publishing.reset()


def failure_for(message: OutboundMessage, kind: SendKind = "send") -> PlatformError | None:
    """A template carries its directive in a parameter (GR-23)."""
    template = message.template
    text = " ".join(template.params) if template is not None else message.text
    return failure_for_text(text, kind)


def failure_for_text(text: str | None, kind: SendKind) -> PlatformError | None:
    for index, (only, error) in enumerate(_FAILURES):
        if only is None or only == kind:
            del _FAILURES[index]
            return error
    match = DIRECTIVE.search(text or "")
    return _error(match.group(1), None) if match else None


def record(account_ref: str, recipient_ref: str, message: OutboundMessage) -> str:
    mid = f"sandbox_mid_{secrets.token_hex(8)}"
    SENT.append(SandboxSend(account_ref, recipient_ref, message, mid))
    return mid


def record_private_reply(account_ref: str, comment_ref: str, message: OutboundMessage) -> str:
    mid = f"sandbox_mid_{secrets.token_hex(8)}"
    PRIVATE_REPLIES.append(SandboxSend(account_ref, comment_ref, message, mid))
    return mid


def record_comment_reply(account_ref: str, comment_ref: str, text: str) -> str:
    reply_id = f"sandbox_reply_{secrets.token_hex(8)}"
    COMMENT_REPLIES.append(SandboxCommentReply(account_ref, comment_ref, text, reply_id))
    return reply_id


def record_reaction(
    account_ref: str, recipient_ref: str, platform_message_id: str, emoji: str | None
) -> None:
    REACTIONS.append(SandboxReaction(account_ref, recipient_ref, platform_message_id, emoji))


def record_moderation(account_ref: str, comment_ref: str, action: ModerationAction) -> None:
    MODERATION.append(SandboxModeration(account_ref, comment_ref, action))


def _error(code: str, retry_after_s: float | None) -> PlatformError:
    retryable = False if code == "delivery_unknown" else None
    return PlatformError(
        code,
        retryable=retryable,
        platform_code="sandbox",
        message=f"Sandbox failure: {code}",
        retry_after_s=retry_after_s,
    )
