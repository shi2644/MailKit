"""calendar feed for subscribed system calendars

Revision ID: 20261117_0008
Revises: 20261117_0007
Create Date: 2026-11-17
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision: str = "20261117_0008"
down_revision: str | None = "20261117_0007"
branch_labels: str | None = None
depends_on: str | None = None


def upgrade() -> None:
    """新增日历订阅源表。"""
    op.create_table(
        "calendar_feeds",
        sa.Column("id", sa.String(length=36), nullable=False),
        sa.Column("user_id", sa.String(length=36), nullable=False),
        sa.Column("token", sa.String(length=64), nullable=False),
        sa.Column("payload", sa.JSON(), nullable=True),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("CURRENT_TIMESTAMP"),
            nullable=False,
        ),
        sa.ForeignKeyConstraint(["user_id"], ["users.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("user_id", name="uq_calendar_feeds_user"),
    )
    op.create_index("ix_calendar_feeds_user_id", "calendar_feeds", ["user_id"])
    op.create_index(
        "ix_calendar_feeds_token", "calendar_feeds", ["token"], unique=True
    )


def downgrade() -> None:
    """回滚日历订阅源表。"""
    op.drop_index("ix_calendar_feeds_token", table_name="calendar_feeds")
    op.drop_index("ix_calendar_feeds_user_id", table_name="calendar_feeds")
    op.drop_table("calendar_feeds")
