"""mailbox test binding flow

Revision ID: 20261119_0010
Revises: 20261118_0009
Create Date: 2026-11-19
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision: str = "20261119_0010"
down_revision: str | None = "20261118_0009"
branch_labels: str | None = None
depends_on: str | None = None


def upgrade() -> None:
    """新增邮箱绑定测试表。"""
    op.create_table(
        "mailbox_test_bindings",
        sa.Column("id", sa.String(length=36), nullable=False),
        sa.Column("user_id", sa.String(length=36), nullable=False),
        sa.Column("address", sa.String(length=254), nullable=False),
        sa.Column("provider", sa.String(length=30), nullable=False),
        sa.Column("token", sa.String(length=64), nullable=False),
        sa.Column("status", sa.String(length=20), nullable=False),
        sa.Column("forwarder_address", sa.String(length=254), nullable=True),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("CURRENT_TIMESTAMP"),
            nullable=False,
        ),
        sa.Column("succeeded_at", sa.DateTime(timezone=True), nullable=True),
        sa.ForeignKeyConstraint(["user_id"], ["users.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("token", name="uq_mailbox_test_bindings_token"),
    )
    op.create_index(
        "ix_mailbox_test_bindings_user_id",
        "mailbox_test_bindings",
        ["user_id"],
    )
    op.create_index(
        "ix_mailbox_test_bindings_token",
        "mailbox_test_bindings",
        ["token"],
        unique=True,
    )
    op.create_index(
        "ix_mailbox_test_bindings_status",
        "mailbox_test_bindings",
        ["status"],
    )


def downgrade() -> None:
    """回滚邮箱绑定测试表。"""
    op.drop_index(
        "ix_mailbox_test_bindings_status", table_name="mailbox_test_bindings"
    )
    op.drop_index(
        "ix_mailbox_test_bindings_token", table_name="mailbox_test_bindings"
    )
    op.drop_index(
        "ix_mailbox_test_bindings_user_id", table_name="mailbox_test_bindings"
    )
    op.drop_table("mailbox_test_bindings")
