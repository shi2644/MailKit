"""chat trace llm calls

Revision ID: 20261206_0032
Revises: 20261206_0031
Create Date: 2026-12-06
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision: str = "20261206_0032"
down_revision: str | None = "20261206_0031"
branch_labels: str | None = None
depends_on: str | None = None


def upgrade() -> None:
    """轨迹增加本轮模型调用的提示词与输出。"""
    op.add_column(
        "chat_traces",
        sa.Column(
            "llm_calls",
            sa.JSON(),
            nullable=True,
            comment="本轮模型调用的提示词与输出，仅后台排查",
        ),
    )


def downgrade() -> None:
    """回滚模型调用记录列。"""
    op.drop_column("chat_traces", "llm_calls")
