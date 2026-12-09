"""mailbox aliases: match name-based address to student-id mailbox

Revision ID: 20261117_0005
Revises: 20261114_0004
Create Date: 2026-11-17
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision: str = "20261117_0005"
down_revision: str | None = "20261114_0004"
branch_labels: str | None = None
depends_on: str | None = None


def upgrade() -> None:
    """新增邮箱别名表。"""
    op.create_table(
        "mailbox_aliases",
        sa.Column("id", sa.String(length=36), nullable=False),
        sa.Column("mailbox_id", sa.String(length=36), nullable=False),
        sa.Column("address", sa.String(length=254), nullable=False),
        sa.Column("source", sa.String(length=30), nullable=False),
        sa.Column("status", sa.String(length=20), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("CURRENT_TIMESTAMP"),
            nullable=False,
        ),
        sa.Column("last_seen_at", sa.DateTime(timezone=True), nullable=True),
        sa.ForeignKeyConstraint(
            ["mailbox_id"], ["mailboxes.id"], ondelete="CASCADE"
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("address", name="uq_mailbox_aliases_address"),
    )
    op.create_index(
        "ix_mailbox_aliases_mailbox_id", "mailbox_aliases", ["mailbox_id"]
    )
    op.create_index("ix_mailbox_aliases_status", "mailbox_aliases", ["status"])


def downgrade() -> None:
    """回滚邮箱别名表。"""
    op.drop_index("ix_mailbox_aliases_status", table_name="mailbox_aliases")
    op.drop_index("ix_mailbox_aliases_mailbox_id", table_name="mailbox_aliases")
    op.drop_table("mailbox_aliases")
