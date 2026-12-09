"""email attachment content id

Revision ID: 20261123_0013
Revises: 20261123_0012
Create Date: 2026-11-23
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision: str = "20261123_0013"
down_revision: str | None = "20261123_0012"
branch_labels: str | None = None
depends_on: str | None = None


def upgrade() -> None:
    """新增附件 Content-ID 字段，用于还原 HTML 正文中的 cid 图片。"""
    op.add_column(
        "email_attachments",
        sa.Column("content_id", sa.String(length=255), nullable=True),
    )
    op.create_index(
        "ix_email_attachments_content_id",
        "email_attachments",
        ["content_id"],
    )


def downgrade() -> None:
    """回滚附件 Content-ID 字段。"""
    op.drop_index(
        "ix_email_attachments_content_id", table_name="email_attachments"
    )
    op.drop_column("email_attachments", "content_id")
