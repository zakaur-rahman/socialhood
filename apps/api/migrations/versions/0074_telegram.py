"""Telegram chats (C-239): social_accounts.platform and webhook_events.provider allow ``telegram``.

Expand-only: two wider checks, no rows change.

Revision ID: 0074
Revises: 0073
Create Date: 2026-12-26 12:00:00.000000+00:00
"""

from __future__ import annotations

from collections.abc import Sequence

from alembic import op

revision: str = "0074"
down_revision: str | None = "0073"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

PLATFORMS = ("instagram", "whatsapp", "facebook", "linkedin", "web", "youtube")
PROVIDERS = ("instagram", "whatsapp", "facebook", "shopify", "razorpay", "dodo", "clerk")


def _swap(table: str, column: str, values: Sequence[str]) -> None:
    listed = ", ".join(f"'{v}'" for v in values)
    op.drop_constraint(op.f(f"ck_{table}_{column}"), table, type_="check")
    op.create_check_constraint(op.f(f"ck_{table}_{column}"), table, f"{column} IN ({listed})")


def upgrade() -> None:
    _swap("social_accounts", "platform", (*PLATFORMS, "telegram"))
    _swap("webhook_events", "provider", (*PROVIDERS, "telegram"))


def downgrade() -> None:
    # Fails while Telegram rows exist: remove those first.
    _swap("webhook_events", "provider", PROVIDERS)
    _swap("social_accounts", "platform", PLATFORMS)
