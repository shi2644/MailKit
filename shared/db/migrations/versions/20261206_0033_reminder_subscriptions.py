"""reminder subscriptions

Revision ID: 20261206_0033
Revises: 20261206_0032
Create Date: 2026-12-06
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision: str = "20261206_0033"
down_revision: str | None = "20261206_0032"
branch_labels: str | None = None
depends_on: str | None = None


def upgrade() -> None:
    """创建单次/周期提醒订阅表。"""
    op.create_table(
        "reminder_subscriptions",
        sa.Column("id", sa.String(length=36), primary_key=True),
        sa.Column("user_id", sa.String(length=36), nullable=False),
        sa.Column(
            "kind", sa.String(length=20), nullable=False, server_default="event"
        ),
        sa.Column(
            "title", sa.String(length=200), nullable=False, server_default=""
        ),
        sa.Column("calendar_event_id", sa.String(length=36), nullable=True),
        sa.Column("rrule", sa.String(length=20), nullable=True),
        sa.Column("weekdays", sa.JSON(), nullable=True),
        sa.Column("time_of_day", sa.String(length=5), nullable=True),
        sa.Column(
            "lead_minutes", sa.Integer(), nullable=False, server_default="10"
        ),
        sa.Column(
            "channel", sa.String(length=20), nullable=False, server_default="wechat"
        ),
        sa.Column(
            "enabled", sa.Boolean(), nullable=False, server_default=sa.true()
        ),
        sa.Column("next_run_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("last_run_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.func.now(),
            nullable=False,
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.func.now(),
            nullable=False,
        ),
        sa.ForeignKeyConstraint(["user_id"], ["users.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(
            ["calendar_event_id"], ["calendar_events.id"], ondelete="CASCADE"
        ),
        sa.UniqueConstraint(
            "user_id",
            "calendar_event_id",
            name="uq_reminder_subscriptions_user_event",
        ),
    )
    op.create_index(
        "ix_reminder_subscriptions_user_id",
        "reminder_subscriptions",
        ["user_id"],
    )
    op.create_index(
        "ix_reminder_subscriptions_kind",
        "reminder_subscriptions",
        ["kind"],
    )
    op.create_index(
        "ix_reminder_subscriptions_calendar_event_id",
        "reminder_subscriptions",
        ["calendar_event_id"],
    )
    op.create_index(
        "ix_reminder_subscriptions_enabled",
        "reminder_subscriptions",
        ["enabled"],
    )
    op.create_index(
        "ix_reminder_subscriptions_user_kind",
        "reminder_subscriptions",
        ["user_id", "kind"],
    )


def downgrade() -> None:
    """删除提醒订阅表。"""
    op.drop_index(
        "ix_reminder_subscriptions_user_kind",
        table_name="reminder_subscriptions",
    )
    op.drop_index(
        "ix_reminder_subscriptions_enabled",
        table_name="reminder_subscriptions",
    )
    op.drop_index(
        "ix_reminder_subscriptions_calendar_event_id",
        table_name="reminder_subscriptions",
    )
    op.drop_index(
        "ix_reminder_subscriptions_kind",
        table_name="reminder_subscriptions",
    )
    op.drop_index(
        "ix_reminder_subscriptions_user_id",
        table_name="reminder_subscriptions",
    )
    op.drop_table("reminder_subscriptions")
