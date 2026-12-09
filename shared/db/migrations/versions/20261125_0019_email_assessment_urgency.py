"""email assessment urgency

Revision ID: 20261125_0019
Revises: 20261125_0018
Create Date: 2026-11-25
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision: str = "20261125_0019"
down_revision: str | None = "20261125_0018"
branch_labels: str | None = None
depends_on: str | None = None


def upgrade() -> None:
    """为研判结果增加时间维度紧急性（四象限横轴）与紧急性分数。"""
    op.add_column(
        "email_assessments",
        sa.Column(
            "urgency",
            sa.String(length=20),
            nullable=False,
            server_default="later",
            comment="时间维度紧急性：urgent / today / this_week / later",
        ),
    )
    op.add_column(
        "email_assessments",
        sa.Column(
            "urgency_score",
            sa.Float(),
            nullable=False,
            server_default="0",
            comment="紧急性分数 0–1，按最早硬截止的临近程度，用于排序细化",
        ),
    )
    op.create_index(
        "ix_email_assessments_urgency",
        "email_assessments",
        ["urgency"],
    )


def downgrade() -> None:
    """回滚紧急性字段。"""
    op.drop_index("ix_email_assessments_urgency", table_name="email_assessments")
    op.drop_column("email_assessments", "urgency_score")
    op.drop_column("email_assessments", "urgency")
