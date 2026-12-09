"""agent issue reports

Revision ID: 20261207_0034
Revises: 20261206_0033
Create Date: 2026-12-07
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision: str = "20261207_0034"
down_revision: str | None = "20261206_0033"
branch_labels: str | None = None
depends_on: str | None = None


def upgrade() -> None:
    """新增聊天助手问题反馈表。"""
    op.create_table(
        "agent_issue_reports",
        sa.Column("id", sa.String(length=36), nullable=False),
        sa.Column("user_id", sa.String(length=36), nullable=False),
        sa.Column("session_id", sa.String(length=36), nullable=True),
        sa.Column(
            "source",
            sa.String(length=20),
            nullable=False,
            server_default="app",
            comment="app / wechat",
        ),
        sa.Column("issue_text", sa.Text(), nullable=False),
        sa.Column(
            "context",
            sa.JSON(),
            nullable=True,
            comment="最近对话与上一轮 Agent 轨迹快照",
        ),
        sa.Column(
            "status",
            sa.String(length=20),
            nullable=False,
            server_default="open",
            comment="open / resolved / ignored",
        ),
        sa.Column("admin_note", sa.Text(), nullable=True),
        sa.Column("resolved_at", sa.DateTime(timezone=True), nullable=True),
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
        sa.ForeignKeyConstraint(
            ["session_id"], ["chat_sessions.id"], ondelete="SET NULL"
        ),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(
        "ix_agent_issue_reports_user_id",
        "agent_issue_reports",
        ["user_id"],
        unique=False,
    )
    op.create_index(
        "ix_agent_issue_reports_session_id",
        "agent_issue_reports",
        ["session_id"],
        unique=False,
    )
    op.create_index(
        "ix_agent_issue_reports_source",
        "agent_issue_reports",
        ["source"],
        unique=False,
    )
    op.create_index(
        "ix_agent_issue_reports_status",
        "agent_issue_reports",
        ["status"],
        unique=False,
    )
    op.create_index(
        "ix_agent_issue_reports_created_at",
        "agent_issue_reports",
        ["created_at"],
        unique=False,
    )
    op.create_index(
        "ix_agent_issue_reports_status_created",
        "agent_issue_reports",
        ["status", "created_at"],
        unique=False,
    )
    op.create_index(
        "ix_agent_issue_reports_user_created",
        "agent_issue_reports",
        ["user_id", "created_at"],
        unique=False,
    )


def downgrade() -> None:
    """回滚聊天助手问题反馈表。"""
    op.drop_index(
        "ix_agent_issue_reports_user_created",
        table_name="agent_issue_reports",
    )
    op.drop_index(
        "ix_agent_issue_reports_status_created",
        table_name="agent_issue_reports",
    )
    op.drop_index(
        "ix_agent_issue_reports_created_at",
        table_name="agent_issue_reports",
    )
    op.drop_index(
        "ix_agent_issue_reports_status",
        table_name="agent_issue_reports",
    )
    op.drop_index(
        "ix_agent_issue_reports_source",
        table_name="agent_issue_reports",
    )
    op.drop_index(
        "ix_agent_issue_reports_session_id",
        table_name="agent_issue_reports",
    )
    op.drop_index(
        "ix_agent_issue_reports_user_id",
        table_name="agent_issue_reports",
    )
    op.drop_table("agent_issue_reports")
