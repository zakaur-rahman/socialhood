"""A post's figures at 12 h (C-233): a metric snapshot's window may be ``12h``.

The Performance card offers 1 h, 6 h, 12 h, 24 h and a week; 12 h was not recorded. Expand-only: a
wider check, no rows change.

Revision ID: 0073
Revises: 0072
Create Date: 2026-12-24 12:00:00.000000+00:00
"""

from __future__ import annotations

from collections.abc import Sequence

from alembic import op

revision: str = "0073"
down_revision: str | None = "0072"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

WINDOW_CHECK = "ck_post_metric_snapshots_window"
OLD_WINDOWS = ("1h", "6h", "23h", "24h", "72h", "7d", "30d", "connect")
NEW_WINDOWS = ("1h", "6h", "12h", "23h", "24h", "72h", "7d", "30d", "connect")


def _condition(values: Sequence[str]) -> str:
    listed = ", ".join(f"'{v}'" for v in values)
    return f'"window" IN ({listed})'


def upgrade() -> None:
    op.drop_constraint(op.f(WINDOW_CHECK), "post_metric_snapshots", type_="check")
    op.create_check_constraint(op.f(WINDOW_CHECK), "post_metric_snapshots", _condition(NEW_WINDOWS))


def downgrade() -> None:
    op.execute("DELETE FROM post_metric_snapshots WHERE \"window\" = '12h'")
    op.drop_constraint(op.f(WINDOW_CHECK), "post_metric_snapshots", type_="check")
    op.create_check_constraint(op.f(WINDOW_CHECK), "post_metric_snapshots", _condition(OLD_WINDOWS))
