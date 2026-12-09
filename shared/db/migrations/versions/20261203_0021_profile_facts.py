"""profile facts

Revision ID: 20261203_0021
Revises: 20261203_0020
Create Date: 2026-12-03
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision: str = "20261203_0021"
down_revision: str | None = "20261203_0020"
branch_labels: str | None = None
depends_on: str | None = None


def upgrade() -> None:
    """新增可扩展画像事实表，支持喜好/状态/目标及时间窗口。"""
    op.create_table(
        "profile_facts",
        sa.Column("id", sa.String(length=36), nullable=False),
        sa.Column("user_id", sa.String(length=36), nullable=False),
        sa.Column(
            "category",
            sa.String(length=30),
            nullable=False,
            comment="identity / preference / state / goal / constraint / context / trait",
        ),
        sa.Column(
            "key",
            sa.String(length=50),
            nullable=False,
            comment="语义键，如 role、preference、life_state、goal、city",
        ),
        sa.Column("value", sa.JSON(), nullable=False),
        sa.Column(
            "polarity",
            sa.String(length=10),
            nullable=True,
            comment="仅 preference 使用：like / dislike / neutral",
        ),
        sa.Column("strength", sa.Integer(), nullable=False, server_default="5"),
        sa.Column("confidence", sa.Float(), nullable=False, server_default="1"),
        sa.Column(
            "source", sa.String(length=20), nullable=False, server_default="chat"
        ),
        sa.Column(
            "status",
            sa.String(length=20),
            nullable=False,
            server_default="active",
            comment="active / superseded / ended / archived",
        ),
        sa.Column(
            "valid_from",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.func.now(),
        ),
        sa.Column("valid_to", sa.DateTime(timezone=True), nullable=True),
        sa.Column("last_confirmed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column(
            "mention_count", sa.Integer(), nullable=False, server_default="1"
        ),
        sa.Column("evidence", sa.JSON(), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.func.now(),
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.func.now(),
        ),
        sa.ForeignKeyConstraint(["user_id"], ["users.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(
        "ix_profile_facts_user_id", "profile_facts", ["user_id"], unique=False
    )
    op.create_index(
        "ix_profile_facts_category", "profile_facts", ["category"], unique=False
    )
    op.create_index(
        "ix_profile_facts_status", "profile_facts", ["status"], unique=False
    )
    op.create_index(
        "ix_profile_facts_user_category_status",
        "profile_facts",
        ["user_id", "category", "status"],
        unique=False,
    )
    op.create_index(
        "ix_profile_facts_user_key", "profile_facts", ["user_id", "key"], unique=False
    )


def downgrade() -> None:
    """回滚画像事实表。"""
    op.drop_index("ix_profile_facts_user_key", table_name="profile_facts")
    op.drop_index(
        "ix_profile_facts_user_category_status", table_name="profile_facts"
    )
    op.drop_index("ix_profile_facts_status", table_name="profile_facts")
    op.drop_index("ix_profile_facts_category", table_name="profile_facts")
    op.drop_index("ix_profile_facts_user_id", table_name="profile_facts")
    op.drop_table("profile_facts")
