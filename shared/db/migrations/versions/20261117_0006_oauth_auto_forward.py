"""oauth flows and mailbox oauth credentials for auto forwarding

Revision ID: 20261117_0006
Revises: 20261117_0005
Create Date: 2026-11-17
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision: str = "20261117_0006"
down_revision: str | None = "20261117_0005"
branch_labels: str | None = None
depends_on: str | None = None


def upgrade() -> None:
    """新增 OAuth 授权流程与邮箱凭证表。"""
    op.create_table(
        "oauth_flows",
        sa.Column("id", sa.String(length=36), nullable=False),
        sa.Column("user_id", sa.String(length=36), nullable=False),
        sa.Column("mailbox_id", sa.String(length=36), nullable=False),
        sa.Column("provider", sa.String(length=30), nullable=False),
        sa.Column("device_code_encrypted", sa.Text(), nullable=True),
        sa.Column("user_code", sa.String(length=40), nullable=False),
        sa.Column("verification_uri", sa.String(length=500), nullable=False),
        sa.Column("interval_seconds", sa.Integer(), nullable=False),
        sa.Column("status", sa.String(length=20), nullable=False),
        sa.Column("error_message", sa.String(length=300), nullable=True),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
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
        sa.ForeignKeyConstraint(
            ["mailbox_id"], ["mailboxes.id"], ondelete="CASCADE"
        ),
        sa.ForeignKeyConstraint(["user_id"], ["users.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_oauth_flows_user_id", "oauth_flows", ["user_id"])
    op.create_index("ix_oauth_flows_mailbox_id", "oauth_flows", ["mailbox_id"])
    op.create_index("ix_oauth_flows_status", "oauth_flows", ["status"])

    op.create_table(
        "mailbox_oauth_credentials",
        sa.Column("id", sa.String(length=36), nullable=False),
        sa.Column("mailbox_id", sa.String(length=36), nullable=False),
        sa.Column("provider", sa.String(length=30), nullable=False),
        sa.Column("account_email", sa.String(length=254), nullable=False),
        sa.Column("refresh_token_encrypted", sa.Text(), nullable=False),
        sa.Column("scopes", sa.String(length=500), nullable=False),
        sa.Column("rule_id", sa.String(length=255), nullable=True),
        sa.Column("rule_name", sa.String(length=100), nullable=False),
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
        sa.ForeignKeyConstraint(
            ["mailbox_id"], ["mailboxes.id"], ondelete="CASCADE"
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint(
            "mailbox_id", name="uq_mailbox_oauth_credentials_mailbox"
        ),
    )
    op.create_index(
        "ix_mailbox_oauth_credentials_mailbox_id",
        "mailbox_oauth_credentials",
        ["mailbox_id"],
    )


def downgrade() -> None:
    """回滚 OAuth 自动转发相关表。"""
    op.drop_index(
        "ix_mailbox_oauth_credentials_mailbox_id",
        table_name="mailbox_oauth_credentials",
    )
    op.drop_table("mailbox_oauth_credentials")
    op.drop_index("ix_oauth_flows_status", table_name="oauth_flows")
    op.drop_index("ix_oauth_flows_mailbox_id", table_name="oauth_flows")
    op.drop_index("ix_oauth_flows_user_id", table_name="oauth_flows")
    op.drop_table("oauth_flows")
