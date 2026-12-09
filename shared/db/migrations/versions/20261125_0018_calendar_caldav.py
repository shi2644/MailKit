"""calendar caldav accounts

Revision ID: 20261125_0018
Revises: 20261125_0017
Create Date: 2026-11-25
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision: str = "20261125_0018"
down_revision: str | None = "20261125_0017"
branch_labels: str | None = None
depends_on: str | None = None


def upgrade() -> None:
    """新增用户 CalDAV 账户表。"""
    op.create_table(
        "calendar_caldav_accounts",
        sa.Column("id", sa.String(length=36), nullable=False),
        sa.Column("user_id", sa.String(length=36), nullable=False),
        sa.Column("username", sa.String(length=64), nullable=False),
        sa.Column("password_encrypted", sa.String(length=500), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("CURRENT_TIMESTAMP"),
            nullable=False,
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("CURRENT_TIMESTAMP"),
            nullable=False,
        ),
        sa.ForeignKeyConstraint(["user_id"], ["users.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(
        "ix_calendar_caldav_accounts_user_id",
        "calendar_caldav_accounts",
        ["user_id"],
        unique=True,
    )
    op.create_index(
        "ix_calendar_caldav_accounts_username",
        "calendar_caldav_accounts",
        ["username"],
        unique=True,
    )


def downgrade() -> None:
    """回滚 CalDAV 账户表。"""
    op.drop_index(
        "ix_calendar_caldav_accounts_username",
        table_name="calendar_caldav_accounts",
    )
    op.drop_index(
        "ix_calendar_caldav_accounts_user_id",
        table_name="calendar_caldav_accounts",
    )
    op.drop_table("calendar_caldav_accounts")
