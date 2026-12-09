"""email archive reason

Revision ID: 20261208_0037
Revises: 20261208_0036
Create Date: 2026-12-08
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision: str = "20261208_0037"
down_revision: str | None = "20261208_0036"
branch_labels: str | None = None
depends_on: str | None = None


def upgrade() -> None:
    op.add_column(
        "emails",
        sa.Column(
            "archive_reason_text",
            sa.String(length=300),
            nullable=True,
            comment="面向用户的归档理由",
        ),
    )


def downgrade() -> None:
    op.drop_column("emails", "archive_reason_text")
