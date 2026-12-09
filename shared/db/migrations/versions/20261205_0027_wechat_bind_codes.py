"""wechat bind codes

Revision ID: 20261205_0027
Revises: 20261205_0026
Create Date: 2026-12-05
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision: str = "20261205_0027"
down_revision: str | None = "20261205_0026"
branch_labels: str | None = None
depends_on: str | None = None


def upgrade() -> None:
    """创建服务号 openid 与小程序用户的短期绑定码表。"""
    op.create_table(
        "wechat_bind_codes",
        sa.Column("id", sa.String(length=36), primary_key=True),
        sa.Column("code_hash", sa.String(length=64), nullable=False),
        sa.Column("mp_openid", sa.String(length=128), nullable=False),
        sa.Column(
            "expires_at",
            sa.DateTime(timezone=True),
            nullable=False,
        ),
        sa.Column(
            "consumed_at",
            sa.DateTime(timezone=True),
            nullable=True,
        ),
        sa.Column(
            "attempts",
            sa.Integer(),
            nullable=False,
            server_default="0",
        ),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.func.now(),
            nullable=False,
        ),
    )
    op.create_index(
        "ix_wechat_bind_codes_code_hash",
        "wechat_bind_codes",
        ["code_hash"],
        unique=True,
    )
    op.create_index(
        "ix_wechat_bind_codes_mp_openid",
        "wechat_bind_codes",
        ["mp_openid"],
    )
    op.create_index(
        "ix_wechat_bind_codes_openid_created",
        "wechat_bind_codes",
        ["mp_openid", "created_at"],
    )


def downgrade() -> None:
    """删除绑定码表。"""
    op.drop_index(
        "ix_wechat_bind_codes_openid_created",
        table_name="wechat_bind_codes",
    )
    op.drop_index(
        "ix_wechat_bind_codes_mp_openid",
        table_name="wechat_bind_codes",
    )
    op.drop_index(
        "ix_wechat_bind_codes_code_hash",
        table_name="wechat_bind_codes",
    )
    op.drop_table("wechat_bind_codes")
