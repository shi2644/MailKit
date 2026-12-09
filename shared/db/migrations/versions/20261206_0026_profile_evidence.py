"""profile evidence

Revision ID: 20261206_0026
Revises: 20261204_0025
Create Date: 2026-12-06
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision: str = "20261206_0026"
down_revision: str | None = "20261204_0025"
branch_labels: str | None = None
depends_on: str | None = None


def upgrade() -> None:
    """新增画像证据表，记录自述与行为来源，不存正文。"""
    op.create_table(
        "profile_evidence",
        sa.Column("id", sa.String(length=36), nullable=False),
        sa.Column("user_id", sa.String(length=36), nullable=False),
        sa.Column("fact_id", sa.String(length=36), nullable=True),
        sa.Column(
            "kind",
            sa.String(length=20),
            nullable=False,
            comment="chat_statement / email_action / calendar_action / "
            "user_verdict / observation",
        ),
        sa.Column(
            "ref_type",
            sa.String(length=20),
            nullable=True,
            comment="email / calendar_event / chat_message / profile",
        ),
        sa.Column("ref_id", sa.String(length=36), nullable=True),
        sa.Column(
            "signal",
            sa.String(length=10),
            nullable=False,
            server_default="neutral",
            comment="positive / negative / neutral",
        ),
        sa.Column("weight", sa.Float(), nullable=False, server_default="0.5"),
        sa.Column(
            "note",
            sa.String(length=200),
            nullable=True,
            comment="一句短说明，不存正文",
        ),
        sa.Column(
            "observed_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.func.now(),
        ),
        sa.ForeignKeyConstraint(["user_id"], ["users.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["fact_id"], ["profile_facts.id"], ondelete="SET NULL"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(
        "ix_profile_evidence_user_id", "profile_evidence", ["user_id"], unique=False
    )
    op.create_index(
        "ix_profile_evidence_fact_id", "profile_evidence", ["fact_id"], unique=False
    )
    op.create_index(
        "ix_profile_evidence_observed_at",
        "profile_evidence",
        ["observed_at"],
        unique=False,
    )
    op.create_index(
        "ix_profile_evidence_user_observed",
        "profile_evidence",
        ["user_id", "observed_at"],
        unique=False,
    )


def downgrade() -> None:
    """回滚画像证据表。"""
    op.drop_index("ix_profile_evidence_user_observed", table_name="profile_evidence")
    op.drop_index("ix_profile_evidence_observed_at", table_name="profile_evidence")
    op.drop_index("ix_profile_evidence_fact_id", table_name="profile_evidence")
    op.drop_index("ix_profile_evidence_user_id", table_name="profile_evidence")
    op.drop_table("profile_evidence")
