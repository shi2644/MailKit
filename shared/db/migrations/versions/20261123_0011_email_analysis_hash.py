"""email body hash and analysis cache

Revision ID: 20261123_0011
Revises: 20261119_0010
Create Date: 2026-11-23
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision: str = "20261123_0011"
down_revision: str | None = "20261119_0010"
branch_labels: str | None = None
depends_on: str | None = None


def upgrade() -> None:
    """新增正文哈希字段与 AI 分析缓存表。"""
    op.add_column(
        "emails", sa.Column("body_sha256", sa.String(length=64), nullable=True)
    )
    op.add_column("emails", sa.Column("analysis_json", sa.JSON(), nullable=True))
    op.add_column(
        "emails", sa.Column("analysis_source", sa.String(length=20), nullable=True)
    )
    op.create_index("ix_emails_body_sha256", "emails", ["body_sha256"])

    op.create_table(
        "email_analysis_cache",
        sa.Column("id", sa.String(length=36), nullable=False),
        sa.Column("body_sha256", sa.String(length=64), nullable=False),
        sa.Column("analysis", sa.JSON(), nullable=True),
        sa.Column("model_version", sa.String(length=50), nullable=False),
        sa.Column("hit_count", sa.Integer(), nullable=False),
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
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(
        "ix_email_analysis_cache_body_sha256",
        "email_analysis_cache",
        ["body_sha256"],
        unique=True,
    )


def downgrade() -> None:
    """回滚正文哈希字段与分析缓存表。"""
    op.drop_index(
        "ix_email_analysis_cache_body_sha256", table_name="email_analysis_cache"
    )
    op.drop_table("email_analysis_cache")
    op.drop_index("ix_emails_body_sha256", table_name="emails")
    op.drop_column("emails", "analysis_source")
    op.drop_column("emails", "analysis_json")
    op.drop_column("emails", "body_sha256")
