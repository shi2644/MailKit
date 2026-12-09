"""rich profile: personality / mbti / wants

Revision ID: 20261204_0025
Revises: 20261204_0024
Create Date: 2026-12-04
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision: str = "20261204_0025"
down_revision: str | None = "20261204_0024"
branch_labels: str | None = None
depends_on: str | None = None


def upgrade() -> None:
    """画像增加性格关键词、MBTI 与想做的事。"""
    op.add_column(
        "user_profiles",
        sa.Column(
            "personality",
            sa.JSON(),
            nullable=True,
            comment="性格关键词列表，如理性、好奇、慢热",
        ),
    )
    op.add_column(
        "user_profiles",
        sa.Column(
            "mbti",
            sa.String(length=20),
            nullable=True,
            comment="MBTI，统一大写",
        ),
    )
    op.add_column(
        "user_profiles",
        sa.Column(
            "wants",
            sa.JSON(),
            nullable=True,
            comment="想做的事/想尝试的事",
        ),
    )


def downgrade() -> None:
    """回滚性格、MBTI 与想做的事。"""
    op.drop_column("user_profiles", "wants")
    op.drop_column("user_profiles", "mbti")
    op.drop_column("user_profiles", "personality")
