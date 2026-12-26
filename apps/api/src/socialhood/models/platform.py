"""Platform plumbing (§5.9): stored webhook events.

Not tenant-scoped; an event is routed to its workspace when processed.
"""

from __future__ import annotations

import uuid
from datetime import datetime
from enum import StrEnum
from typing import Any

from sqlalchemy import (
    CheckConstraint,
    DateTime,
    Index,
    SmallInteger,
    Text,
    UniqueConstraint,
    func,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from socialhood.db.base import Base, IdMixin
from socialhood.models.identity import _in


class WebhookProvider(StrEnum):
    INSTAGRAM = "instagram"
    WHATSAPP = "whatsapp"
    FACEBOOK = "facebook"
    SHOPIFY = "shopify"  # GR-31: product webhooks
    RAZORPAY = "razorpay"  # GR-32: payment link webhooks
    DODO = "dodo"
    CLERK = "clerk"
    TELEGRAM = "telegram"  # C-239


class WebhookStatus(StrEnum):
    RECEIVED = "received"
    PROCESSING = "processing"
    PROCESSED = "processed"
    IGNORED = "ignored"
    FAILED = "failed"


class WebhookEvent(IdMixin, Base):
    __tablename__ = "webhook_events"

    provider: Mapped[str] = mapped_column(Text)
    dedupe_key: Mapped[str] = mapped_column(Text)
    event_type: Mapped[str] = mapped_column(Text)
    platform_account_id: Mapped[str | None] = mapped_column(Text)
    workspace_id: Mapped[uuid.UUID | None] = mapped_column()
    payload: Mapped[dict[str, Any]] = mapped_column(JSONB)
    status: Mapped[str] = mapped_column(Text, server_default=text("'received'"))
    attempts: Mapped[int] = mapped_column(SmallInteger, server_default=text("0"))
    last_error: Mapped[str | None] = mapped_column(Text)
    received_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )
    processed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    # When the provider says the event happened (Dodo's payload ``timestamp``), for ordering
    # (TR-BIL-02: an event older than subscriptions.last_event_at is ignored). Null when the
    # provider gives none.
    occurred_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))

    __table_args__ = (
        UniqueConstraint("provider", "dedupe_key"),
        Index("ix_webhook_events_status_received_at", "status", "received_at"),
        CheckConstraint(_in("provider", WebhookProvider), name="provider"),
        CheckConstraint(_in("status", WebhookStatus), name="status"),
    )


class DeletionStatus(StrEnum):
    RECEIVED = "received"  # pending: the job hasn't started
    PROCESSING = "processing"  # in progress: accounts disconnected, their purges running
    COMPLETED = "completed"  # every purge finished
    FAILED = "failed"  # a purge failed and is being retried (back to processing on the retry)


class DataDeletionRequest(IdMixin, Base):
    """Meta data-deletion callbacks (F-16, FR-PRV-01). Not tenant-scoped: one request can touch
    every workspace that holds data about that platform user."""

    __tablename__ = "data_deletion_requests"

    confirmation_code: Mapped[str] = mapped_column(Text, unique=True)
    platform: Mapped[str] = mapped_column(Text)
    platform_user_id: Mapped[str] = mapped_column(Text)
    status: Mapped[str] = mapped_column(Text, server_default=text("'received'"))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    completed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))

    __table_args__ = (CheckConstraint(_in("status", DeletionStatus), name="status"),)
