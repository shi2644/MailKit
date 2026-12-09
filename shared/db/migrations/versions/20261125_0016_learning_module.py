"""learning module

Revision ID: 20261125_0016
Revises: 20261125_0015
Create Date: 2026-11-25
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision: str = "20261125_0016"
down_revision: str | None = "20261125_0015"
branch_labels: str | None = None
depends_on: str | None = None


def upgrade() -> None:
    """新增数据学习：开关、金标准、复核队列与回归评测表。"""
    op.create_table(
        "learning_settings",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("enabled", sa.Boolean(), nullable=False),
        sa.Column("updated_by", sa.String(length=254), nullable=True),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("CURRENT_TIMESTAMP"),
            nullable=False,
        ),
        sa.PrimaryKeyConstraint("id"),
    )

    op.create_table(
        "learning_gold_examples",
        sa.Column("id", sa.String(length=36), nullable=False),
        sa.Column("email_id", sa.String(length=36), nullable=False),
        sa.Column("label_json", sa.JSON(), nullable=False),
        sa.Column("category", sa.String(length=50), nullable=False),
        sa.Column("keywords", sa.String(length=255), nullable=False),
        sa.Column("status", sa.String(length=20), nullable=False),
        sa.Column("is_few_shot", sa.Boolean(), nullable=False),
        sa.Column("created_by", sa.String(length=254), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("CURRENT_TIMESTAMP"),
            nullable=False,
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("CURRENT_TIMESTAMP"),
            nullable=False,
        ),
        sa.ForeignKeyConstraint(["email_id"], ["emails.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(
        "ix_learning_gold_examples_email_id",
        "learning_gold_examples",
        ["email_id"],
        unique=True,
    )
    op.create_index(
        "ix_learning_gold_examples_status",
        "learning_gold_examples",
        ["status"],
    )
    op.create_index(
        "ix_learning_gold_examples_created_at",
        "learning_gold_examples",
        ["created_at"],
    )

    op.create_table(
        "learning_review_items",
        sa.Column("id", sa.String(length=36), nullable=False),
        sa.Column("email_id", sa.String(length=36), nullable=False),
        sa.Column("reason", sa.String(length=30), nullable=False),
        sa.Column("status", sa.String(length=20), nullable=False),
        sa.Column("current_json", sa.JSON(), nullable=True),
        sa.Column("label_json", sa.JSON(), nullable=True),
        sa.Column("category", sa.String(length=50), nullable=False),
        sa.Column("keywords", sa.String(length=255), nullable=False),
        sa.Column("reviewed_by", sa.String(length=254), nullable=True),
        sa.Column("reviewed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("CURRENT_TIMESTAMP"),
            nullable=False,
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("CURRENT_TIMESTAMP"),
            nullable=False,
        ),
        sa.ForeignKeyConstraint(["email_id"], ["emails.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(
        "ix_learning_review_items_email_id",
        "learning_review_items",
        ["email_id"],
        unique=True,
    )
    op.create_index(
        "ix_learning_review_items_reason", "learning_review_items", ["reason"]
    )
    op.create_index(
        "ix_learning_review_items_status", "learning_review_items", ["status"]
    )
    op.create_index(
        "ix_learning_review_items_created_at",
        "learning_review_items",
        ["created_at"],
    )

    op.create_table(
        "learning_evaluation_runs",
        sa.Column("id", sa.String(length=36), nullable=False),
        sa.Column("status", sa.String(length=20), nullable=False),
        sa.Column("prompt_version", sa.String(length=50), nullable=False),
        sa.Column("model_version", sa.String(length=50), nullable=False),
        sa.Column("total", sa.Integer(), nullable=False),
        sa.Column("completed", sa.Integer(), nullable=False),
        sa.Column("metrics", sa.JSON(), nullable=True),
        sa.Column("error", sa.Text(), nullable=True),
        sa.Column("created_by", sa.String(length=254), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("CURRENT_TIMESTAMP"),
            nullable=False,
        ),
        sa.Column("started_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("finished_at", sa.DateTime(timezone=True), nullable=True),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(
        "ix_learning_evaluation_runs_status",
        "learning_evaluation_runs",
        ["status"],
    )
    op.create_index(
        "ix_learning_evaluation_runs_created_at",
        "learning_evaluation_runs",
        ["created_at"],
    )

    op.create_table(
        "learning_evaluation_results",
        sa.Column("id", sa.String(length=36), nullable=False),
        sa.Column("run_id", sa.String(length=36), nullable=False),
        sa.Column("gold_example_id", sa.String(length=36), nullable=False),
        sa.Column("email_id", sa.String(length=36), nullable=False),
        sa.Column("status", sa.String(length=20), nullable=False),
        sa.Column("predicted_json", sa.JSON(), nullable=True),
        sa.Column("metrics", sa.JSON(), nullable=True),
        sa.Column("error", sa.Text(), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("CURRENT_TIMESTAMP"),
            nullable=False,
        ),
        sa.ForeignKeyConstraint(
            ["run_id"], ["learning_evaluation_runs.id"], ondelete="CASCADE"
        ),
        sa.ForeignKeyConstraint(
            ["gold_example_id"],
            ["learning_gold_examples.id"],
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(["email_id"], ["emails.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint(
            "run_id",
            "gold_example_id",
            name="uq_learning_evaluation_results_run_gold",
        ),
    )
    op.create_index(
        "ix_learning_evaluation_results_run_id",
        "learning_evaluation_results",
        ["run_id"],
    )
    op.create_index(
        "ix_learning_evaluation_results_gold_example_id",
        "learning_evaluation_results",
        ["gold_example_id"],
    )
    op.create_index(
        "ix_learning_evaluation_results_email_id",
        "learning_evaluation_results",
        ["email_id"],
    )
    op.create_index(
        "ix_learning_evaluation_results_created_at",
        "learning_evaluation_results",
        ["created_at"],
    )


def downgrade() -> None:
    """回滚数据学习表。"""
    op.drop_index(
        "ix_learning_evaluation_results_created_at",
        table_name="learning_evaluation_results",
    )
    op.drop_index(
        "ix_learning_evaluation_results_email_id",
        table_name="learning_evaluation_results",
    )
    op.drop_index(
        "ix_learning_evaluation_results_gold_example_id",
        table_name="learning_evaluation_results",
    )
    op.drop_index(
        "ix_learning_evaluation_results_run_id",
        table_name="learning_evaluation_results",
    )
    op.drop_table("learning_evaluation_results")

    op.drop_index(
        "ix_learning_evaluation_runs_created_at",
        table_name="learning_evaluation_runs",
    )
    op.drop_index(
        "ix_learning_evaluation_runs_status",
        table_name="learning_evaluation_runs",
    )
    op.drop_table("learning_evaluation_runs")

    op.drop_index(
        "ix_learning_review_items_created_at",
        table_name="learning_review_items",
    )
    op.drop_index(
        "ix_learning_review_items_status", table_name="learning_review_items"
    )
    op.drop_index(
        "ix_learning_review_items_reason", table_name="learning_review_items"
    )
    op.drop_index(
        "ix_learning_review_items_email_id",
        table_name="learning_review_items",
    )
    op.drop_table("learning_review_items")

    op.drop_index(
        "ix_learning_gold_examples_created_at",
        table_name="learning_gold_examples",
    )
    op.drop_index(
        "ix_learning_gold_examples_status",
        table_name="learning_gold_examples",
    )
    op.drop_index(
        "ix_learning_gold_examples_email_id",
        table_name="learning_gold_examples",
    )
    op.drop_table("learning_gold_examples")

    op.drop_table("learning_settings")
