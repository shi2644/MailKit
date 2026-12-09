"""topic aliases learned from ambiguous recommendations

Revision ID: 20261208_0040
Revises: 20261208_0039
Create Date: 2026-12-08
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision: str = "20261208_0040"
down_revision: str | None = "20261208_0039"
branch_labels: str | None = None
depends_on: str | None = None


def upgrade() -> None:
    op.create_table(
        "topic_aliases",
        sa.Column("id", sa.String(length=36), nullable=False),
        sa.Column("tag", sa.String(length=80), nullable=False),
        sa.Column("canonical_topic", sa.String(length=30), nullable=False),
        sa.Column("parent_topic", sa.String(length=30), nullable=True),
        sa.Column("polarity", sa.String(length=10), nullable=True),
        sa.Column("status", sa.String(length=20), nullable=False),
        sa.Column("source", sa.String(length=20), nullable=False),
        sa.Column("confidence", sa.Float(), nullable=False),
        sa.Column("hit_count", sa.Integer(), nullable=False),
        sa.Column("sample_email_ids", sa.JSON(), nullable=True),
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
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("tag", "canonical_topic", name="uq_topic_aliases_tag_topic"),
    )
    op.create_index("ix_topic_aliases_tag", "topic_aliases", ["tag"])
    op.create_index("ix_topic_aliases_canonical_topic", "topic_aliases", ["canonical_topic"])
    op.create_index("ix_topic_aliases_status", "topic_aliases", ["status"])


def downgrade() -> None:
    op.drop_index("ix_topic_aliases_status", table_name="topic_aliases")
    op.drop_index("ix_topic_aliases_canonical_topic", table_name="topic_aliases")
    op.drop_index("ix_topic_aliases_tag", table_name="topic_aliases")
    op.drop_table("topic_aliases")
