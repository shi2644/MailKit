"""calendar event kind

Revision ID: 20261203_0022
Revises: 20261203_0021
Create Date: 2026-12-03
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision: str = "20261203_0022"
down_revision: str | None = "20261203_0021"
branch_labels: str | None = None
depends_on: str | None = None


def upgrade() -> None:
    """为日程增加类型，供颜色、标题前缀与系统日历分类使用。"""
    op.add_column(
        "calendar_events",
        sa.Column(
            "kind",
            sa.String(length=20),
            nullable=False,
            server_default="notice",
            comment="exam/payment/academic/assignment/competition/activity/outdoor/notice",
        ),
    )
    op.create_index("ix_calendar_events_kind", "calendar_events", ["kind"])


def downgrade() -> None:
    """回滚日程类型。"""
    op.drop_index("ix_calendar_events_kind", table_name="calendar_events")
    op.drop_column("calendar_events", "kind")
