"""email simulation runs

Revision ID: 20261208_0038
Revises: 20261208_0037
Create Date: 2026-12-08
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision: str = "20261208_0038"
down_revision: str | None = "20261208_0037"
branch_labels: str | None = None
depends_on: str | None = None


def upgrade() -> None:
    op.create_table(
        "email_simulation_runs",
        sa.Column("id", sa.String(length=36), nullable=False),
        sa.Column("created_by", sa.String(length=254), nullable=False),
        sa.Column("target_email", sa.String(length=254), nullable=False),
        sa.Column("kind", sa.String(length=30), nullable=False),
        sa.Column("subject", sa.String(length=300), nullable=False),
        sa.Column("token", sa.String(length=40), nullable=False),
        sa.Column("message_id", sa.String(length=255), nullable=True),
        sa.Column("status", sa.String(length=20), nullable=False),
        sa.Column("error", sa.String(length=500), nullable=True),
        sa.Column("email_id", sa.String(length=36), nullable=True),
        sa.Column("sent_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.func.now(),
        ),
        sa.ForeignKeyConstraint(["email_id"], ["emails.id"], ondelete="SET NULL"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("token"),
    )
    op.create_index(
        "ix_email_simulation_runs_target_email",
        "email_simulation_runs",
        ["target_email"],
    )
    op.create_index(
        "ix_email_simulation_runs_token",
        "email_simulation_runs",
        ["token"],
        unique=True,
    )
    op.create_index(
        "ix_email_simulation_runs_status",
        "email_simulation_runs",
        ["status"],
    )
    op.create_index(
        "ix_email_simulation_runs_email_id",
        "email_simulation_runs",
        ["email_id"],
    )
    op.create_index(
        "ix_email_simulation_runs_created_at",
        "email_simulation_runs",
        ["created_at"],
    )
    op.create_index(
        "ix_email_simulation_runs_created",
        "email_simulation_runs",
        ["created_at"],
    )


def downgrade() -> None:
    op.drop_index("ix_email_simulation_runs_created", table_name="email_simulation_runs")
    op.drop_index("ix_email_simulation_runs_created_at", table_name="email_simulation_runs")
    op.drop_index("ix_email_simulation_runs_email_id", table_name="email_simulation_runs")
    op.drop_index("ix_email_simulation_runs_status", table_name="email_simulation_runs")
    op.drop_index("ix_email_simulation_runs_token", table_name="email_simulation_runs")
    op.drop_index("ix_email_simulation_runs_target_email", table_name="email_simulation_runs")
    op.drop_table("email_simulation_runs")
