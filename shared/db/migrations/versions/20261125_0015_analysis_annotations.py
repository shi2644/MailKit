"""analysis annotations

Revision ID: 20261125_0015
Revises: 20261124_0014
Create Date: 2026-11-25
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision: str = "20261125_0015"
down_revision: str | None = "20261124_0014"
branch_labels: str | None = None
depends_on: str | None = None


def upgrade() -> None:
    """新增管理员研判标注表，保存建议与提交时的完整 JSON 快照。"""
    op.create_table(
        "analysis_annotations",
        sa.Column("id", sa.String(length=36), nullable=False),
        sa.Column("email_id", sa.String(length=36), nullable=False),
        sa.Column("admin_email", sa.String(length=254), nullable=False),
        sa.Column("suggestion", sa.Text(), nullable=False),
        sa.Column("analysis_json", sa.JSON(), nullable=True),
        sa.Column("model_version", sa.String(length=50), nullable=False),
        sa.Column("prompt_version", sa.String(length=50), nullable=False),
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
        "ix_analysis_annotations_email_id",
        "analysis_annotations",
        ["email_id"],
    )
    op.create_index(
        "ix_analysis_annotations_created_at",
        "analysis_annotations",
        ["created_at"],
    )


def downgrade() -> None:
    """回滚管理员研判标注表。"""
    op.drop_index(
        "ix_analysis_annotations_created_at",
        table_name="analysis_annotations",
    )
    op.drop_index(
        "ix_analysis_annotations_email_id",
        table_name="analysis_annotations",
    )
    op.drop_table("analysis_annotations")
