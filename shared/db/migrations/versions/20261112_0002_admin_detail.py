"""admin detail: personas, email body, attachments, reasoning

Revision ID: 20261112_0002
Revises: 20261112_0001
Create Date: 2026-11-12
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision: str = "20261112_0002"
down_revision: str | None = "20261112_0001"
branch_labels: str | None = None
depends_on: str | None = None


def upgrade() -> None:
    """添加角色画像、邮件正文/收件人、附件与推理步骤。"""
    op.create_table(
        "user_personas",
        sa.Column("id", sa.String(length=36), nullable=False),
        sa.Column("user_id", sa.String(length=36), nullable=False),
        sa.Column("name", sa.String(length=50), nullable=False),
        sa.Column("subtitle", sa.String(length=100), nullable=False),
        sa.Column("description", sa.Text(), nullable=False),
        sa.Column("topics", sa.JSON(), nullable=True),
        sa.Column("priority", sa.String(length=20), nullable=False),
        sa.Column("is_active", sa.Boolean(), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("CURRENT_TIMESTAMP"),
            nullable=False,
        ),
        sa.ForeignKeyConstraint(["user_id"], ["users.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(
        "ix_user_personas_user_id", "user_personas", ["user_id"], unique=False
    )

    op.add_column("emails", sa.Column("recipients", sa.JSON(), nullable=True))
    op.add_column(
        "emails",
        sa.Column("body_text", sa.Text(), server_default=sa.text("''"), nullable=False),
    )
    op.add_column(
        "emails",
        sa.Column("body_html", sa.Text(), server_default=sa.text("''"), nullable=False),
    )

    op.create_table(
        "email_attachments",
        sa.Column("id", sa.String(length=36), nullable=False),
        sa.Column("email_id", sa.String(length=36), nullable=False),
        sa.Column("filename", sa.String(length=255), nullable=False),
        sa.Column("content_type", sa.String(length=100), nullable=False),
        sa.Column("size_bytes", sa.Integer(), nullable=False),
        sa.Column("content", sa.LargeBinary(), nullable=False),
        sa.Column("is_inline", sa.Boolean(), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("CURRENT_TIMESTAMP"),
            nullable=False,
        ),
        sa.ForeignKeyConstraint(["email_id"], ["emails.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(
        "ix_email_attachments_email_id",
        "email_attachments",
        ["email_id"],
        unique=False,
    )

    op.add_column(
        "email_assessments", sa.Column("reasoning_steps", sa.JSON(), nullable=True)
    )


def downgrade() -> None:
    """回滚本次新增的表与列。"""
    op.drop_column("email_assessments", "reasoning_steps")
    op.drop_table("email_attachments")
    op.drop_column("emails", "body_html")
    op.drop_column("emails", "body_text")
    op.drop_column("emails", "recipients")
    op.drop_table("user_personas")
