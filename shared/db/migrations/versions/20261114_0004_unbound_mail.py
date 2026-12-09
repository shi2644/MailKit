"""unbound mail: blacklist and quarantine

Revision ID: 20261114_0004
Revises: 20261112_0003
Create Date: 2026-11-14
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision: str = "20261114_0004"
down_revision: str | None = "20261112_0003"
branch_labels: str | None = None
depends_on: str | None = None


def upgrade() -> None:
    """新增未绑定收件人黑名单与待分析邮件表。"""
    op.create_table(
        "email_blacklist",
        sa.Column("id", sa.String(length=36), nullable=False),
        sa.Column("address", sa.String(length=254), nullable=False),
        sa.Column("reason", sa.String(length=50), nullable=False),
        sa.Column("hit_count", sa.Integer(), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("CURRENT_TIMESTAMP"),
            nullable=False,
        ),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(
        "ix_email_blacklist_address",
        "email_blacklist",
        ["address"],
        unique=True,
    )

    op.create_table(
        "unbound_emails",
        sa.Column("id", sa.String(length=36), nullable=False),
        sa.Column("address", sa.String(length=254), nullable=False),
        sa.Column("sender_name", sa.String(length=200), nullable=True),
        sa.Column("sender_address", sa.String(length=254), nullable=True),
        sa.Column("subject", sa.String(length=500), nullable=False),
        sa.Column("body_text", sa.Text(), nullable=False),
        sa.Column("raw_mime", sa.LargeBinary(), nullable=False),
        sa.Column("uid", sa.String(length=64), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("CURRENT_TIMESTAMP"),
            nullable=False,
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("uid", "address", name="uq_unbound_emails_uid_address"),
    )
    op.create_index("ix_unbound_emails_address", "unbound_emails", ["address"])


def downgrade() -> None:
    """回滚未绑定邮件相关表。"""
    op.drop_index("ix_unbound_emails_address", table_name="unbound_emails")
    op.drop_table("unbound_emails")
    op.drop_index("ix_email_blacklist_address", table_name="email_blacklist")
    op.drop_table("email_blacklist")
