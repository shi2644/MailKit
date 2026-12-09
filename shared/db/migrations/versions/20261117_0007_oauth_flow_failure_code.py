"""oauth flow failure code for admin consent detection

Revision ID: 20261117_0007
Revises: 20261117_0006
Create Date: 2026-11-17
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision: str = "20261117_0007"
down_revision: str | None = "20261117_0006"
branch_labels: str | None = None
depends_on: str | None = None


def upgrade() -> None:
    """记录失败原因码，用于区分「需要管理员批准」。"""
    op.add_column(
        "oauth_flows",
        sa.Column("failure_code", sa.String(length=50), nullable=True),
    )


def downgrade() -> None:
    """移除失败原因码列。"""
    op.drop_column("oauth_flows", "failure_code")
