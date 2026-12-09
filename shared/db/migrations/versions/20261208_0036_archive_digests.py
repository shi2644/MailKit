"""archive digests and delivery retry

Revision ID: 20261208_0036
Revises: 20261208_0035
Create Date: 2026-12-08
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision: str = "20261208_0036"
down_revision: str | None = "20261208_0035"
branch_labels: str | None = None
depends_on: str | None = None


def upgrade() -> None:
    """新增归档简报、增量归档时间与通知重试字段。"""
    op.add_column(
        "emails",
        sa.Column(
            "archived_at",
            sa.DateTime(timezone=True),
            nullable=True,
            comment="进入归档状态的时间",
        ),
    )
    op.add_column(
        "emails",
        sa.Column(
            "archive_digested_at",
            sa.DateTime(timezone=True),
            nullable=True,
            comment="被归档简报收录的时间",
        ),
    )
    op.create_index("ix_emails_archived_at", "emails", ["archived_at"])
    op.create_index(
        "ix_emails_archive_digested_at", "emails", ["archive_digested_at"]
    )

    op.add_column(
        "notifications",
        sa.Column(
            "retry_count",
            sa.Integer(),
            nullable=False,
            server_default="0",
        ),
    )
    op.add_column(
        "notifications",
        sa.Column("next_attempt_at", sa.DateTime(timezone=True), nullable=True),
    )
    op.add_column(
        "notifications",
        sa.Column("last_error", sa.String(length=300), nullable=True),
    )
    op.create_index(
        "ix_notifications_next_attempt_at",
        "notifications",
        ["next_attempt_at"],
    )

    op.create_table(
        "archive_digests",
        sa.Column("id", sa.String(length=36), nullable=False),
        sa.Column("user_id", sa.String(length=36), nullable=False),
        sa.Column("title", sa.String(length=200), nullable=False),
        sa.Column("summary", sa.Text(), nullable=False),
        sa.Column("email_count", sa.Integer(), nullable=False),
        sa.Column("email_ids", sa.JSON(), nullable=True),
        sa.Column("window_start", sa.DateTime(timezone=True), nullable=False),
        sa.Column("window_end", sa.DateTime(timezone=True), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.func.now(),
        ),
        sa.ForeignKeyConstraint(["user_id"], ["users.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint(
            "user_id", "window_end", name="uq_archive_digests_user_window"
        ),
    )
    op.create_index(
        "ix_archive_digests_user_id", "archive_digests", ["user_id"]
    )
    op.create_index(
        "ix_archive_digests_window_end",
        "archive_digests",
        ["window_end"],
    )
    op.create_index(
        "ix_archive_digests_created_at",
        "archive_digests",
        ["created_at"],
    )
    op.create_index(
        "ix_archive_digests_user_created",
        "archive_digests",
        ["user_id", "created_at"],
    )


def downgrade() -> None:
    """回滚归档简报与重试字段。"""
    op.drop_index("ix_archive_digests_user_created", table_name="archive_digests")
    op.drop_index("ix_archive_digests_created_at", table_name="archive_digests")
    op.drop_index("ix_archive_digests_window_end", table_name="archive_digests")
    op.drop_index("ix_archive_digests_user_id", table_name="archive_digests")
    op.drop_table("archive_digests")

    op.drop_index("ix_notifications_next_attempt_at", table_name="notifications")
    op.drop_column("notifications", "last_error")
    op.drop_column("notifications", "next_attempt_at")
    op.drop_column("notifications", "retry_count")

    op.drop_index("ix_emails_archive_digested_at", table_name="emails")
    op.drop_index("ix_emails_archived_at", table_name="emails")
    op.drop_column("emails", "archive_digested_at")
    op.drop_column("emails", "archived_at")
