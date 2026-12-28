"""Posts deleted on their platform (C-246): media_items.removed_at hides them from the lists.

Expand-only: one nullable column, no rows change.

Revision ID: 0075
Revises: 0074
Create Date: 2026-12-28 12:00:00.000000+00:00
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0075"
down_revision: str | None = "0074"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column("media_items", sa.Column("removed_at", sa.DateTime(timezone=True), nullable=True))


def downgrade() -> None:
    op.drop_column("media_items", "removed_at")
