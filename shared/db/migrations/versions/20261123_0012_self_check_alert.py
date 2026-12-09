"""self check runs and system alerts

Revision ID: 20261123_0012
Revises: 20261123_0011
Create Date: 2026-11-23
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision: str = "20261123_0012"
down_revision: str | None = "20261123_0011"
branch_labels: str | None = None
depends_on: str | None = None


def upgrade() -> None:
    """新增自检运行记录与系统告警表。"""
    op.create_table(
        "self_check_runs",
        sa.Column("id", sa.String(length=36), nullable=False),
        sa.Column("check_code", sa.String(length=50), nullable=False),
        sa.Column("status", sa.String(length=20), nullable=False),
        sa.Column("summary", sa.String(length=300), nullable=False),
        sa.Column(
            "checked_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("CURRENT_TIMESTAMP"),
            nullable=False,
        ),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(
        "ix_self_check_runs_check_code", "self_check_runs", ["check_code"]
    )
    op.create_index(
        "ix_self_check_runs_checked_at", "self_check_runs", ["checked_at"]
    )

    op.create_table(
        "system_alerts",
        sa.Column("id", sa.String(length=36), nullable=False),
        sa.Column("check_code", sa.String(length=50), nullable=False),
        sa.Column("severity", sa.String(length=20), nullable=False),
        sa.Column("title", sa.String(length=200), nullable=False),
        sa.Column("detail", sa.Text(), nullable=False),
        sa.Column("status", sa.String(length=20), nullable=False),
        sa.Column("first_seen_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("last_seen_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("resolved_at", sa.DateTime(timezone=True), nullable=True),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(
        "ix_system_alerts_check_code", "system_alerts", ["check_code"]
    )
    op.create_index("ix_system_alerts_status", "system_alerts", ["status"])
    op.create_index(
        "uq_system_alerts_active_check",
        "system_alerts",
        ["check_code"],
        unique=True,
        postgresql_where=sa.text("status = 'active'"),
    )


def downgrade() -> None:
    """回滚自检运行记录与系统告警表。"""
    op.drop_index("uq_system_alerts_active_check", table_name="system_alerts")
    op.drop_index("ix_system_alerts_status", table_name="system_alerts")
    op.drop_index("ix_system_alerts_check_code", table_name="system_alerts")
    op.drop_table("system_alerts")
    op.drop_index("ix_self_check_runs_checked_at", table_name="self_check_runs")
    op.drop_index("ix_self_check_runs_check_code", table_name="self_check_runs")
    op.drop_table("self_check_runs")
