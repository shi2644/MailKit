"""agent failures

Revision ID: 20261208_0035
Revises: 20261207_0034
Create Date: 2026-12-08
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision: str = "20261208_0035"
down_revision: str | None = "20261207_0034"
branch_labels: str | None = None
depends_on: str | None = None


def upgrade() -> None:
    """新增助手异常留痕表。"""
    op.create_table(
        "agent_failures",
        sa.Column("id", sa.String(length=36), nullable=False),
        sa.Column("user_id", sa.String(length=36), nullable=True),
        sa.Column("session_id", sa.String(length=36), nullable=True),
        sa.Column(
            "source",
            sa.String(length=20),
            nullable=False,
            server_default="app",
            comment="app / wechat",
        ),
        sa.Column(
            "stage",
            sa.String(length=30),
            nullable=False,
            server_default="orchestrate",
            comment="orchestrate / route / handler / empty_reply / wechat_api / timeout",
        ),
        sa.Column("request_text", sa.Text(), nullable=False),
        sa.Column("reason", sa.String(length=500), nullable=False),
        sa.Column("detail", sa.Text(), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.func.now(),
        ),
        sa.ForeignKeyConstraint(["user_id"], ["users.id"], ondelete="SET NULL"),
        sa.ForeignKeyConstraint(
            ["session_id"], ["chat_sessions.id"], ondelete="SET NULL"
        ),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(
        "ix_agent_failures_user_id",
        "agent_failures",
        ["user_id"],
        unique=False,
    )
    op.create_index(
        "ix_agent_failures_session_id",
        "agent_failures",
        ["session_id"],
        unique=False,
    )
    op.create_index(
        "ix_agent_failures_source",
        "agent_failures",
        ["source"],
        unique=False,
    )
    op.create_index(
        "ix_agent_failures_stage",
        "agent_failures",
        ["stage"],
        unique=False,
    )
    op.create_index(
        "ix_agent_failures_created_at",
        "agent_failures",
        ["created_at"],
        unique=False,
    )
    op.create_index(
        "ix_agent_failures_source_created",
        "agent_failures",
        ["source", "created_at"],
        unique=False,
    )
    op.create_index(
        "ix_agent_failures_stage_created",
        "agent_failures",
        ["stage", "created_at"],
        unique=False,
    )


def downgrade() -> None:
    """回滚助手异常留痕表。"""
    op.drop_index(
        "ix_agent_failures_stage_created", table_name="agent_failures"
    )
    op.drop_index(
        "ix_agent_failures_source_created", table_name="agent_failures"
    )
    op.drop_index("ix_agent_failures_created_at", table_name="agent_failures")
    op.drop_index("ix_agent_failures_stage", table_name="agent_failures")
    op.drop_index("ix_agent_failures_source", table_name="agent_failures")
    op.drop_index("ix_agent_failures_session_id", table_name="agent_failures")
    op.drop_index("ix_agent_failures_user_id", table_name="agent_failures")
    op.drop_table("agent_failures")
