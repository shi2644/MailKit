"""user profile extras

Revision ID: 20261203_0020
Revises: 20261125_0019
Create Date: 2026-12-03
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision: str = "20261203_0020"
down_revision: str | None = "20261125_0019"
branch_labels: str | None = None
depends_on: str | None = None


def upgrade() -> None:
    """为画像增加可扩展 JSON，承接聊天采集状态与暂未稳定的维度。"""
    op.add_column(
        "user_profiles",
        sa.Column(
            "extras",
            sa.JSON(),
            nullable=True,
            comment="可扩展画像事实；稳定后再升为独立列",
        ),
    )


def downgrade() -> None:
    """回滚可扩展画像字段。"""
    op.drop_column("user_profiles", "extras")
