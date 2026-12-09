"""chat traces

Revision ID: 20261206_0031
Revises: 20261206_0030
Create Date: 2026-12-06
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision: str = "20261206_0031"
down_revision: str | None = "20261206_0030"
branch_labels: str | None = None
depends_on: str | None = None


def upgrade() -> None:
    """新增每轮对话的 Agent 轨迹表。"""
    op.create_table(
        "chat_traces",
        sa.Column("id", sa.String(length=36), nullable=False),
        sa.Column("user_id", sa.String(length=36), nullable=False),
        sa.Column("session_id", sa.String(length=36), nullable=False),
        sa.Column("message_id", sa.String(length=36), nullable=True),
        sa.Column(
            "task", sa.String(length=20), nullable=False, server_default="chat"
        ),
        sa.Column(
            "action", sa.String(length=30), nullable=False, server_default="none"
        ),
        sa.Column(
            "route_source",
            sa.String(length=20),
            nullable=False,
            server_default="rule",
            comment="rule / llm / legacy / verdict / state / fallback",
        ),
        sa.Column(
            "reason",
            sa.String(length=300),
            nullable=True,
            comment="路由或模型给出的一句话判断依据",
        ),
        sa.Column("keyword", sa.String(length=100), nullable=True),
        sa.Column("confidence", sa.Float(), nullable=False, server_default="1"),
        sa.Column("route_ms", sa.Integer(), nullable=True),
        sa.Column("handler_ms", sa.Integer(), nullable=True),
        sa.Column(
            "steps",
            sa.JSON(),
            nullable=True,
            comment="[{step,title,detail,elapsed_ms}]",
        ),
        sa.Column("reply", sa.String(length=500), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.func.now(),
        ),
        sa.ForeignKeyConstraint(["user_id"], ["users.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(
            ["session_id"], ["chat_sessions.id"], ondelete="CASCADE"
        ),
        sa.ForeignKeyConstraint(
            ["message_id"], ["chat_messages.id"], ondelete="CASCADE"
        ),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(
        "ix_chat_traces_user_id", "chat_traces", ["user_id"], unique=False
    )
    op.create_index(
        "ix_chat_traces_session_id", "chat_traces", ["session_id"], unique=False
    )
    op.create_index(
        "ix_chat_traces_message_id", "chat_traces", ["message_id"], unique=False
    )
    op.create_index(
        "ix_chat_traces_created_at", "chat_traces", ["created_at"], unique=False
    )
    op.create_index(
        "ix_chat_traces_user_created",
        "chat_traces",
        ["user_id", "created_at"],
        unique=False,
    )
    op.create_index(
        "ix_chat_traces_session_created",
        "chat_traces",
        ["session_id", "created_at"],
        unique=False,
    )


def downgrade() -> None:
    """回滚 Agent 轨迹表。"""
    op.drop_index("ix_chat_traces_session_created", table_name="chat_traces")
    op.drop_index("ix_chat_traces_user_created", table_name="chat_traces")
    op.drop_index("ix_chat_traces_created_at", table_name="chat_traces")
    op.drop_index("ix_chat_traces_message_id", table_name="chat_traces")
    op.drop_index("ix_chat_traces_session_id", table_name="chat_traces")
    op.drop_index("ix_chat_traces_user_id", table_name="chat_traces")
    op.drop_table("chat_traces")
