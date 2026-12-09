"""analysis evaluations

Revision ID: 20261208_0039
Revises: 20261208_0038
Create Date: 2026-12-08
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision: str = "20261208_0039"
down_revision: str | None = "20261208_0038"
branch_labels: str | None = None
depends_on: str | None = None


def upgrade() -> None:
    op.create_table(
        "analysis_evaluations",
        sa.Column("id", sa.String(length=36), nullable=False),
        sa.Column("email_id", sa.String(length=36), nullable=False),
        sa.Column("admin_email", sa.String(length=254), nullable=False),
        sa.Column("overall_rating", sa.Integer(), nullable=False),
        sa.Column("ratings", sa.JSON(), nullable=True),
        sa.Column("tags", sa.JSON(), nullable=True),
        sa.Column("comment", sa.Text(), nullable=False),
        sa.Column("analysis_json", sa.JSON(), nullable=True),
        sa.Column("model_version", sa.String(length=50), nullable=False),
        sa.Column("prompt_version", sa.String(length=50), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.func.now(),
        ),
        sa.ForeignKeyConstraint(["email_id"], ["emails.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(
        "ix_analysis_evaluations_email_id",
        "analysis_evaluations",
        ["email_id"],
    )
    op.create_index(
        "ix_analysis_evaluations_created_at",
        "analysis_evaluations",
        ["created_at"],
    )


def downgrade() -> None:
    op.drop_index("ix_analysis_evaluations_created_at", table_name="analysis_evaluations")
    op.drop_index("ix_analysis_evaluations_email_id", table_name="analysis_evaluations")
    op.drop_table("analysis_evaluations")
