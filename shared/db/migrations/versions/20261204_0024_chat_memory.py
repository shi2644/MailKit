"""chat sessions and messages

Revision ID: 20261204_0024
Revises: 20261204_0023
Create Date: 2026-12-04
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision: str = "20261204_0024"
down_revision: str | None = "20261204_0023"
branch_labels: str | None = None
depends_on: str | None = None


def upgrade() -> None:
    """新增聊天会话与原文表，支持滚动摘要与保留期清理。"""
    op.create_table(
        "chat_sessions",
        sa.Column("id", sa.String(length=36), nullable=False),
        sa.Column("user_id", sa.String(length=36), nullable=False),
        sa.Column(
            "summary",
            sa.Text(),
            nullable=True,
            comment="更早对话的滚动摘要；不包含邮件正文",
        ),
        sa.Column("summary_updated_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column(
            "started_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.func.now(),
        ),
        sa.Column(
            "last_active_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.func.now(),
        ),
        sa.ForeignKeyConstraint(["user_id"], ["users.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(
        "ix_chat_sessions_user_id", "chat_sessions", ["user_id"], unique=False
    )
    op.create_index(
        "ix_chat_sessions_last_active_at",
        "chat_sessions",
        ["last_active_at"],
        unique=False,
    )
    op.create_index(
        "ix_chat_sessions_user_last_active",
        "chat_sessions",
        ["user_id", "last_active_at"],
        unique=False,
    )

    op.create_table(
        "chat_messages",
        sa.Column("id", sa.String(length=36), nullable=False),
        sa.Column("session_id", sa.String(length=36), nullable=False),
        sa.Column(
            "role", sa.String(length=10), nullable=False, comment="user / assistant"
        ),
        sa.Column("content", sa.Text(), nullable=False),
        sa.Column(
            "task",
            sa.String(length=20),
            nullable=True,
            comment="助手回复命中的编排任务",
        ),
        sa.Column(
            "action",
            sa.String(length=20),
            nullable=True,
            comment="助手回复命中的动作",
        ),
        sa.Column(
            "targets",
            sa.JSON(),
            nullable=True,
            comment="对象引用，只存 type/id/title，不存邮件正文",
        ),
        sa.Column(
            "summarized_at",
            sa.DateTime(timezone=True),
            nullable=True,
            comment="非空表示已压缩进会话摘要",
        ),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.func.now(),
        ),
        sa.ForeignKeyConstraint(
            ["session_id"], ["chat_sessions.id"], ondelete="CASCADE"
        ),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(
        "ix_chat_messages_session_id",
        "chat_messages",
        ["session_id"],
        unique=False,
    )
    op.create_index(
        "ix_chat_messages_session_created",
        "chat_messages",
        ["session_id", "created_at"],
        unique=False,
    )
    op.create_index(
        "ix_chat_messages_session_summarized",
        "chat_messages",
        ["session_id", "summarized_at"],
        unique=False,
    )


def downgrade() -> None:
    """回滚聊天会话与原文表。"""
    op.drop_index("ix_chat_messages_session_summarized", table_name="chat_messages")
    op.drop_index("ix_chat_messages_session_created", table_name="chat_messages")
    op.drop_index("ix_chat_messages_session_id", table_name="chat_messages")
    op.drop_table("chat_messages")
    op.drop_index("ix_chat_sessions_user_last_active", table_name="chat_sessions")
    op.drop_index("ix_chat_sessions_last_active_at", table_name="chat_sessions")
    op.drop_index("ix_chat_sessions_user_id", table_name="chat_sessions")
    op.drop_table("chat_sessions")
