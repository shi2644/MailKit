"""email activity / not interested / completed at

Revision ID: 20261204_0023
Revises: 20261203_0022
Create Date: 2026-12-04
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision: str = "20261204_0023"
down_revision: str | None = "20261203_0022"
branch_labels: str | None = None
depends_on: str | None = None


def upgrade() -> None:
    """邮件增加活跃度、不感兴趣与完成时间。"""
    op.add_column(
        "emails",
        sa.Column(
            "activity",
            sa.String(length=10),
            nullable=False,
            server_default="active",
            comment="active=正常；low=低活跃",
        ),
    )
    op.add_column(
        "emails",
        sa.Column(
            "not_interested",
            sa.Boolean(),
            nullable=False,
            server_default=sa.false(),
        ),
    )
    op.add_column(
        "emails",
        sa.Column("completed_at", sa.DateTime(timezone=True), nullable=True),
    )
    op.create_index("ix_emails_activity", "emails", ["activity"])
    op.create_index("ix_emails_not_interested", "emails", ["not_interested"])


def downgrade() -> None:
    """回滚邮件活跃度/不感兴趣/完成时间。"""
    op.drop_index("ix_emails_not_interested", table_name="emails")
    op.drop_index("ix_emails_activity", table_name="emails")
    op.drop_column("emails", "completed_at")
    op.drop_column("emails", "not_interested")
    op.drop_column("emails", "activity")
