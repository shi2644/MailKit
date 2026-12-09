"""evaluation gold snapshot

Revision ID: 20261125_0017
Revises: 20261125_0016
Create Date: 2026-11-25
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision: str = "20261125_0017"
down_revision: str | None = "20261125_0016"
branch_labels: str | None = None
depends_on: str | None = None


def upgrade() -> None:
    """保存评测当时的金标准 JSON 快照。"""
    op.add_column(
        "learning_evaluation_results",
        sa.Column("gold_json", sa.JSON(), nullable=True),
    )


def downgrade() -> None:
    """回滚金标准快照列。"""
    op.drop_column("learning_evaluation_results", "gold_json")
