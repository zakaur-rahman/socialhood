"""Telegram connect shape (C-239)."""

from __future__ import annotations

from datetime import datetime

from socialhood.schemas.common import ResponseModel


class TelegramConnectStart(ResponseModel):
    """Where to go next: the bot's address, with a token that works once, until ``expires_at``."""

    url: str
    qr: str  # the same address as a QR code (an SVG data address), to scan with a phone
    bot_username: str
    expires_at: datetime
