"""Post approval (GR-48): a workspace can ask that posts its agents schedule wait for an owner or
admin. ``workspaces.posts_need_approval`` (off, so nothing changes for existing workspaces); the
post status ``pending_approval``, which keeps its time and format (the ``schedulable`` check) and
is never claimed by the dispatcher; and who last approved or sent back a post, when, and the note
sent with it. Expand-only.

Revision ID: 0072
Revises: 0071
Create Date: 2026-12-18 12:00:00.000000+00:00
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0072"
down_revision: str | None = "0071"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

STATUSES = (
    "'draft', 'scheduled', 'publishing', 'published', 'partially_published', 'failed', 'canceled'"
)


def upgrade() -> None:
    op.add_column(
        "workspaces",
        sa.Column(
            "posts_need_approval", sa.Boolean(), server_default=sa.text("false"), nullable=False
        ),
    )
    op.drop_constraint(op.f("ck_scheduled_posts_status"), "scheduled_posts", type_="check")
    op.create_check_constraint(
        op.f("ck_scheduled_posts_status"),
        "scheduled_posts",
        f"status IN ({STATUSES}, 'pending_approval')",
    )
    op.add_column("scheduled_posts", sa.Column("review_note", sa.Text(), nullable=True))
    op.add_column(
        "scheduled_posts", sa.Column("reviewed_at", sa.DateTime(timezone=True), nullable=True)
    )
    op.add_column("scheduled_posts", sa.Column("reviewed_by_user_id", sa.Uuid(), nullable=True))
    op.create_foreign_key(
        op.f("fk_scheduled_posts_reviewed_by_user_id_users"),
        "scheduled_posts",
        "users",
        ["reviewed_by_user_id"],
        ["id"],
        ondelete="SET NULL",
    )
    op.create_check_constraint(
        op.f("ck_scheduled_posts_review_note_length"),
        "scheduled_posts",
        "review_note IS NULL OR char_length(review_note) BETWEEN 1 AND 500",
    )


def downgrade() -> None:
    # A post still waiting goes back to its author as a draft: nothing publishes unapproved.
    op.execute("UPDATE scheduled_posts SET status = 'draft' WHERE status = 'pending_approval'")
    op.drop_constraint(
        op.f("ck_scheduled_posts_review_note_length"), "scheduled_posts", type_="check"
    )
    op.drop_constraint(
        op.f("fk_scheduled_posts_reviewed_by_user_id_users"), "scheduled_posts", type_="foreignkey"
    )
    op.drop_column("scheduled_posts", "reviewed_by_user_id")
    op.drop_column("scheduled_posts", "reviewed_at")
    op.drop_column("scheduled_posts", "review_note")
    op.drop_constraint(op.f("ck_scheduled_posts_status"), "scheduled_posts", type_="check")
    op.create_check_constraint(
        op.f("ck_scheduled_posts_status"), "scheduled_posts", f"status IN ({STATUSES})"
    )
    op.drop_column("workspaces", "posts_need_approval")
