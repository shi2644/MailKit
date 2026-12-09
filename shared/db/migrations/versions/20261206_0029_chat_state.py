"""chat session state

Revision ID: 20261206_0029
Revises: 20261206_0028
Create Date: 2026-12-06
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision: str = "20261206_0029"
down_revision: str | None = "20261206_0028"
branch_labels: str | None = None
depends_on: str | None = None


def upgrade() -> None:
    """聊天会话增加多轮动作状态。"""
    op.add_column(
        "chat_sessions",
        sa.Column(
            "state",
            sa.JSON(),
            nullable=True,
            comment="多轮动作状态：calendar_draft / plan_draft",
        ),
    )


def downgrade() -> None:
    """删除多轮动作状态。"""
    op.drop_column("chat_sessions", "state")
