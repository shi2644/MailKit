"""canonical mailbox address for duplicate binding checks

Revision ID: 20261118_0009
Revises: 20261117_0008
Create Date: 2026-11-18
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision: str = "20261118_0009"
down_revision: str | None = "20261117_0008"
branch_labels: str | None = None
depends_on: str | None = None


def upgrade() -> None:
    """新增规范化地址列，并保证同一邮箱只有一条有效绑定。"""
    op.add_column(
        "mailboxes",
        sa.Column("canonical_address", sa.String(length=254), nullable=True),
    )
    # 历史数据按小写地址回填；新绑定会写入完整的规范化键。
    op.execute(
        "UPDATE mailboxes SET canonical_address = lower(address) "
        "WHERE canonical_address IS NULL"
    )
    op.create_index(
        "uq_mailboxes_canonical_active",
        "mailboxes",
        ["canonical_address"],
        unique=True,
        postgresql_where=sa.text("unbound_at IS NULL"),
        sqlite_where=sa.text("unbound_at IS NULL"),
    )


def downgrade() -> None:
    """回滚规范化地址列与唯一索引。"""
    op.drop_index("uq_mailboxes_canonical_active", table_name="mailboxes")
    op.drop_column("mailboxes", "canonical_address")
