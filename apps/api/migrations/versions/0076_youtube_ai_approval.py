"""YouTube and AI apps (C-247): ``agent_runs.source`` takes ``mcp`` (a question an AI app asked,
answered without YouTube) and ``comments.platform_read_at`` says when YouTube was last asked about
a comment, so nothing is kept for more than 30 days without asking again.

Expand-only: a wider check and one nullable column, no rows change.

Revision ID: 0076
Revises: 0075
Create Date: 2026-12-30 12:00:00.000000+00:00
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0076"
down_revision: str | None = "0075"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def _source(values: str) -> None:
    op.drop_constraint(op.f("ck_agent_runs_source"), "agent_runs", type_="check")
    op.create_check_constraint(op.f("ck_agent_runs_source"), "agent_runs", f"source IN ({values})")


def upgrade() -> None:
    _source("'ask', 'mcp', 'standing'")
    op.add_column(
        "comments", sa.Column("platform_read_at", sa.DateTime(timezone=True), nullable=True)
    )


def downgrade() -> None:
    op.drop_column("comments", "platform_read_at")
    op.execute("UPDATE agent_runs SET source = 'ask' WHERE source = 'mcp'")
    _source("'ask', 'standing'")
