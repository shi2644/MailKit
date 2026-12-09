"""wechat identity: unionid and service-account openid

Revision ID: 20261205_0026
Revises: 20261204_0025
Create Date: 2026-12-05
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision: str = "20261205_0026"
down_revision: str | None = "20261204_0025"
branch_labels: str | None = None
depends_on: str | None = None


def upgrade() -> None:
    """允许微信用户没有邮箱，并保存 UnionID 与服务号 openid。"""
    op.alter_column(
        "users",
        "login_email",
        existing_type=sa.String(length=254),
        nullable=True,
    )
    op.add_column(
        "users",
        sa.Column(
            "wechat_unionid",
            sa.String(length=64),
            nullable=True,
            comment="微信开放平台 UnionID；小程序与服务号共用",
        ),
    )
    op.add_column(
        "users",
        sa.Column(
            "wechat_mp_openid",
            sa.String(length=128),
            nullable=True,
            comment="服务号 openid；由 wechat_demo 写入",
        ),
    )
    op.create_index(
        "ix_users_wechat_unionid",
        "users",
        ["wechat_unionid"],
        unique=True,
    )
    op.create_index(
        "ix_users_wechat_mp_openid",
        "users",
        ["wechat_mp_openid"],
        unique=True,
    )


def downgrade() -> None:
    """回滚微信身份字段；先把无邮箱用户补成占位邮箱。"""
    op.execute(
        "UPDATE users "
        "SET login_email = 'wx_' || id || '@wechat.local' "
        "WHERE login_email IS NULL"
    )
    op.drop_index("ix_users_wechat_mp_openid", table_name="users")
    op.drop_index("ix_users_wechat_unionid", table_name="users")
    op.drop_column("users", "wechat_mp_openid")
    op.drop_column("users", "wechat_unionid")
    op.alter_column(
        "users",
        "login_email",
        existing_type=sa.String(length=254),
        nullable=False,
    )
