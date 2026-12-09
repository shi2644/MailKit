"""email assessment analysis json

Revision ID: 20261124_0014
Revises: 20261123_0013
Create Date: 2026-11-24
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision: str = "20261124_0014"
down_revision: str | None = "20261123_0013"
branch_labels: str | None = None
depends_on: str | None = None


def upgrade() -> None:
    """研判记录保存完整 JSON，并用邮件上的现有分析结果回填历史数据。"""
    op.add_column(
        "email_assessments",
        sa.Column(
            "analysis_json",
            sa.JSON(),
            nullable=True,
            comment="完整研判 JSON（source/guess/overall_confidence 全量结构）",
        ),
    )
    op.execute(
        """
        UPDATE email_assessments
        SET analysis_json = (
            SELECT emails.analysis_json
            FROM emails
            WHERE emails.id = email_assessments.email_id
        )
        WHERE analysis_json IS NULL
        """
    )


def downgrade() -> None:
    """回滚完整研判 JSON 字段。"""
    op.drop_column("email_assessments", "analysis_json")
