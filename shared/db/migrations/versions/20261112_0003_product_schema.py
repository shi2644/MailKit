"""product schema: profiles, topics, calendar, notifications, consent, auth

Revision ID: 20261112_0003
Revises: 20261112_0002
Create Date: 2026-11-12
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision: str = "20261112_0003"
down_revision: str | None = "20261112_0002"
branch_labels: str | None = None
depends_on: str | None = None

SYSTEM_TOPICS = (
    ("career", "实习与校招", "career", 10),
    ("academic", "论文与会议", "academic", 20),
    ("scholarship", "奖学金通知", "academic", 30),
    ("lab", "实验室动态", "academic", 40),
    ("billing", "账单与续费", "life", 50),
    ("security", "账号与安全", "security", 60),
    ("campus", "校园通知", "academic", 70),
    ("life", "生活与兴趣", "life", 80),
    ("custom", "自定义", "custom", 90),
)


def upgrade() -> None:
    """补齐产品级数据模型：画像、主题、日程、通知、同意与认证。"""
    op.create_table(
        "user_profiles",
        sa.Column("user_id", sa.String(length=36), nullable=False),
        sa.Column("identity_type", sa.String(length=20), nullable=False),
        sa.Column("stage", sa.String(length=20), nullable=True),
        sa.Column("major", sa.String(length=100), nullable=True),
        sa.Column("research_directions", sa.JSON(), nullable=True),
        sa.Column("work_content", sa.String(length=500), nullable=True),
        sa.Column("interests", sa.JSON(), nullable=True),
        sa.Column("rhythms", sa.JSON(), nullable=True),
        sa.Column("reminder_intensity", sa.String(length=30), nullable=False),
        sa.Column("status", sa.String(length=20), nullable=False),
        sa.Column("source", sa.String(length=20), nullable=False),
        sa.Column("version", sa.Integer(), nullable=False),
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
        sa.ForeignKeyConstraint(["user_id"], ["users.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("user_id"),
    )

    op.create_table(
        "topics",
        sa.Column("code", sa.String(length=50), nullable=False),
        sa.Column("name", sa.String(length=50), nullable=False),
        sa.Column("category", sa.String(length=30), nullable=False),
        sa.Column("is_system", sa.Boolean(), nullable=False),
        sa.Column("sort_order", sa.Integer(), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("CURRENT_TIMESTAMP"),
            nullable=False,
        ),
        sa.PrimaryKeyConstraint("code"),
    )

    op.create_table(
        "profile_topics",
        sa.Column("id", sa.String(length=36), nullable=False),
        sa.Column("user_id", sa.String(length=36), nullable=False),
        sa.Column("topic_code", sa.String(length=50), nullable=False),
        sa.Column("weight", sa.Integer(), nullable=False),
        sa.Column("muted", sa.Boolean(), nullable=False),
        sa.Column("source", sa.String(length=20), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("CURRENT_TIMESTAMP"),
            nullable=False,
        ),
        sa.ForeignKeyConstraint(["user_id"], ["users.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["topic_code"], ["topics.code"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint(
            "user_id", "topic_code", name="uq_profile_topics_user_topic"
        ),
    )
    op.create_index(
        "ix_profile_topics_user_id", "profile_topics", ["user_id"], unique=False
    )
    op.create_index(
        "ix_profile_topics_topic_code", "profile_topics", ["topic_code"], unique=False
    )

    op.create_table(
        "devices",
        sa.Column("id", sa.String(length=36), nullable=False),
        sa.Column("user_id", sa.String(length=36), nullable=False),
        sa.Column("platform", sa.String(length=20), nullable=False),
        sa.Column("push_token", sa.String(length=255), nullable=True),
        sa.Column("app_version", sa.String(length=50), nullable=True),
        sa.Column("timezone", sa.String(length=50), nullable=True),
        sa.Column("last_active_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("CURRENT_TIMESTAMP"),
            nullable=False,
        ),
        sa.ForeignKeyConstraint(["user_id"], ["users.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_devices_user_id", "devices", ["user_id"], unique=False)
    op.create_index("ix_devices_push_token", "devices", ["push_token"], unique=False)

    op.create_table(
        "daily_digests",
        sa.Column("id", sa.String(length=36), nullable=False),
        sa.Column("user_id", sa.String(length=36), nullable=False),
        sa.Column("date", sa.Date(), nullable=False),
        sa.Column("total_count", sa.Integer(), nullable=False),
        sa.Column("pending_count", sa.Integer(), nullable=False),
        sa.Column("archived_count", sa.Integer(), nullable=False),
        sa.Column("event_count", sa.Integer(), nullable=False),
        sa.Column(
            "generated_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("CURRENT_TIMESTAMP"),
            nullable=False,
        ),
        sa.Column("read_at", sa.DateTime(timezone=True), nullable=True),
        sa.ForeignKeyConstraint(["user_id"], ["users.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("user_id", "date", name="uq_daily_digests_user_date"),
    )
    op.create_index(
        "ix_daily_digests_user_id", "daily_digests", ["user_id"], unique=False
    )
    op.create_index("ix_daily_digests_date", "daily_digests", ["date"], unique=False)

    op.create_table(
        "calendar_events",
        sa.Column("id", sa.String(length=36), nullable=False),
        sa.Column("user_id", sa.String(length=36), nullable=False),
        sa.Column("title", sa.String(length=200), nullable=False),
        sa.Column("start_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("end_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("all_day", sa.Boolean(), nullable=False),
        sa.Column("location", sa.String(length=200), nullable=True),
        sa.Column("notes", sa.String(length=1000), nullable=True),
        sa.Column("source", sa.String(length=20), nullable=False),
        sa.Column("source_email_id", sa.String(length=36), nullable=True),
        sa.Column("status", sa.String(length=20), nullable=False),
        sa.Column("urgency", sa.String(length=20), nullable=False),
        sa.Column("reminders", sa.JSON(), nullable=True),
        sa.Column("calendar_target", sa.JSON(), nullable=True),
        sa.Column("external_event_id", sa.String(length=255), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("CURRENT_TIMESTAMP"),
            nullable=False,
        ),
        sa.Column("completed_at", sa.DateTime(timezone=True), nullable=True),
        sa.ForeignKeyConstraint(["user_id"], ["users.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(
            ["source_email_id"], ["emails.id"], ondelete="SET NULL"
        ),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(
        "ix_calendar_events_user_id", "calendar_events", ["user_id"], unique=False
    )
    op.create_index(
        "ix_calendar_events_start_at", "calendar_events", ["start_at"], unique=False
    )
    op.create_index(
        "ix_calendar_events_status", "calendar_events", ["status"], unique=False
    )
    op.create_index(
        "ix_calendar_events_source_email_id",
        "calendar_events",
        ["source_email_id"],
        unique=False,
    )

    op.create_table(
        "notifications",
        sa.Column("id", sa.String(length=36), nullable=False),
        sa.Column("user_id", sa.String(length=36), nullable=False),
        sa.Column("type", sa.String(length=30), nullable=False),
        sa.Column("title", sa.String(length=200), nullable=False),
        sa.Column("body", sa.Text(), nullable=False),
        sa.Column("deeplink", sa.String(length=500), nullable=True),
        sa.Column("email_id", sa.String(length=36), nullable=True),
        sa.Column("calendar_event_id", sa.String(length=36), nullable=True),
        sa.Column("scheduled_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("sent_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("status", sa.String(length=20), nullable=False),
        sa.Column("suppress_reason", sa.String(length=100), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("CURRENT_TIMESTAMP"),
            nullable=False,
        ),
        sa.ForeignKeyConstraint(["user_id"], ["users.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["email_id"], ["emails.id"], ondelete="SET NULL"),
        sa.ForeignKeyConstraint(
            ["calendar_event_id"], ["calendar_events.id"], ondelete="SET NULL"
        ),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(
        "ix_notifications_user_id", "notifications", ["user_id"], unique=False
    )
    op.create_index("ix_notifications_type", "notifications", ["type"], unique=False)
    op.create_index(
        "ix_notifications_status", "notifications", ["status"], unique=False
    )
    op.create_index(
        "ix_notifications_email_id", "notifications", ["email_id"], unique=False
    )
    op.create_index(
        "ix_notifications_calendar_event_id",
        "notifications",
        ["calendar_event_id"],
        unique=False,
    )

    op.create_table(
        "profile_changes",
        sa.Column("id", sa.String(length=36), nullable=False),
        sa.Column("user_id", sa.String(length=36), nullable=False),
        sa.Column("version_from", sa.Integer(), nullable=False),
        sa.Column("version_to", sa.Integer(), nullable=False),
        sa.Column("diff", sa.JSON(), nullable=True),
        sa.Column("source", sa.String(length=20), nullable=False),
        sa.Column("confirmed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("CURRENT_TIMESTAMP"),
            nullable=False,
        ),
        sa.ForeignKeyConstraint(["user_id"], ["users.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(
        "ix_profile_changes_user_id", "profile_changes", ["user_id"], unique=False
    )
    op.create_index(
        "ix_profile_changes_created_at", "profile_changes", ["created_at"], unique=False
    )

    op.create_table(
        "consent_records",
        sa.Column("id", sa.String(length=36), nullable=False),
        sa.Column("user_id", sa.String(length=36), nullable=False),
        sa.Column("consent_type", sa.String(length=30), nullable=False),
        sa.Column("version", sa.String(length=30), nullable=False),
        sa.Column("granted_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("revoked_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("ip_hash", sa.String(length=64), nullable=True),
        sa.Column("device_id", sa.String(length=64), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("CURRENT_TIMESTAMP"),
            nullable=False,
        ),
        sa.ForeignKeyConstraint(["user_id"], ["users.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(
        "ix_consent_records_user_id", "consent_records", ["user_id"], unique=False
    )
    op.create_index(
        "ix_consent_records_consent_type",
        "consent_records",
        ["consent_type"],
        unique=False,
    )

    op.create_table(
        "audit_logs",
        sa.Column("id", sa.String(length=36), nullable=False),
        sa.Column("user_id", sa.String(length=36), nullable=True),
        sa.Column("event", sa.String(length=50), nullable=False),
        sa.Column("target", sa.String(length=255), nullable=True),
        sa.Column("result", sa.String(length=20), nullable=False),
        sa.Column("ip_hash", sa.String(length=64), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("CURRENT_TIMESTAMP"),
            nullable=False,
        ),
        sa.ForeignKeyConstraint(["user_id"], ["users.id"], ondelete="SET NULL"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_audit_logs_user_id", "audit_logs", ["user_id"], unique=False)
    op.create_index("ix_audit_logs_event", "audit_logs", ["event"], unique=False)
    op.create_index(
        "ix_audit_logs_created_at", "audit_logs", ["created_at"], unique=False
    )

    op.create_table(
        "auth_sessions",
        sa.Column("id", sa.String(length=36), nullable=False),
        sa.Column("user_id", sa.String(length=36), nullable=False),
        sa.Column("device_id", sa.String(length=36), nullable=True),
        sa.Column("refresh_token_hash", sa.String(length=128), nullable=False),
        sa.Column("status", sa.String(length=20), nullable=False),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("revoked_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("last_used_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("CURRENT_TIMESTAMP"),
            nullable=False,
        ),
        sa.ForeignKeyConstraint(["user_id"], ["users.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["device_id"], ["devices.id"], ondelete="SET NULL"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(
        "ix_auth_sessions_user_id", "auth_sessions", ["user_id"], unique=False
    )
    op.create_index(
        "ix_auth_sessions_device_id", "auth_sessions", ["device_id"], unique=False
    )
    op.create_index(
        "ix_auth_sessions_status", "auth_sessions", ["status"], unique=False
    )
    op.create_index(
        "ix_auth_sessions_refresh_token_hash",
        "auth_sessions",
        ["refresh_token_hash"],
        unique=True,
    )

    op.create_table(
        "verification_codes",
        sa.Column("id", sa.String(length=36), nullable=False),
        sa.Column("email", sa.String(length=254), nullable=False),
        sa.Column("purpose", sa.String(length=30), nullable=False),
        sa.Column("code_hash", sa.String(length=128), nullable=False),
        sa.Column("attempts", sa.Integer(), nullable=False),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("consumed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("CURRENT_TIMESTAMP"),
            nullable=False,
        ),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(
        "ix_verification_codes_email", "verification_codes", ["email"], unique=False
    )
    op.create_index(
        "ix_verification_codes_purpose", "verification_codes", ["purpose"], unique=False
    )
    op.create_index(
        "ix_verification_codes_expires_at",
        "verification_codes",
        ["expires_at"],
        unique=False,
    )
    op.create_index(
        "ix_verification_codes_created_at",
        "verification_codes",
        ["created_at"],
        unique=False,
    )

    op.create_table(
        "assessment_topics",
        sa.Column("id", sa.String(length=36), nullable=False),
        sa.Column("assessment_id", sa.String(length=36), nullable=False),
        sa.Column("topic_code", sa.String(length=50), nullable=False),
        sa.Column("weight", sa.Integer(), nullable=False),
        sa.ForeignKeyConstraint(
            ["assessment_id"], ["email_assessments.id"], ondelete="CASCADE"
        ),
        sa.ForeignKeyConstraint(["topic_code"], ["topics.code"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint(
            "assessment_id", "topic_code", name="uq_assessment_topics_assessment_topic"
        ),
    )
    op.create_index(
        "ix_assessment_topics_assessment_id",
        "assessment_topics",
        ["assessment_id"],
        unique=False,
    )
    op.create_index(
        "ix_assessment_topics_topic_code",
        "assessment_topics",
        ["topic_code"],
        unique=False,
    )

    # 预置系统主题字典。
    topics_table = sa.table(
        "topics",
        sa.column("code", sa.String),
        sa.column("name", sa.String),
        sa.column("category", sa.String),
        sa.column("is_system", sa.Boolean),
        sa.column("sort_order", sa.Integer),
    )
    op.bulk_insert(
        topics_table,
        [
            {
                "code": code,
                "name": name,
                "category": category,
                "is_system": True,
                "sort_order": order,
            }
            for code, name, category, order in SYSTEM_TOPICS
        ],
    )

    # users：登录身份与本地化。
    op.add_column("users", sa.Column("avatar_url", sa.String(length=500)))
    op.add_column("users", sa.Column("wechat_openid", sa.String(length=128)))
    op.add_column("users", sa.Column("apple_sub", sa.String(length=255)))
    op.add_column(
        "users",
        sa.Column(
            "locale",
            sa.String(length=20),
            server_default=sa.text("'zh-CN'"),
            nullable=False,
        ),
    )
    op.add_column(
        "users",
        sa.Column(
            "timezone",
            sa.String(length=50),
            server_default=sa.text("'Asia/Shanghai'"),
            nullable=False,
        ),
    )
    op.create_index("ix_users_wechat_openid", "users", ["wechat_openid"], unique=True)
    op.create_index("ix_users_apple_sub", "users", ["apple_sub"], unique=True)

    # mailboxes：认证方式、同步游标与软删。
    op.add_column("mailboxes", sa.Column("display_name", sa.String(length=50)))
    op.add_column(
        "mailboxes",
        sa.Column(
            "auth_type",
            sa.String(length=20),
            server_default=sa.text("'imap'"),
            nullable=False,
        ),
    )
    op.add_column(
        "mailboxes",
        sa.Column(
            "is_default",
            sa.Boolean(),
            server_default=sa.text("false"),
            nullable=False,
        ),
    )
    op.add_column("mailboxes", sa.Column("sync_cursor", sa.String(length=255)))
    op.add_column("mailboxes", sa.Column("last_error", sa.String(length=200)))
    op.add_column("mailboxes", sa.Column("forward_token", sa.String(length=64)))
    op.add_column("mailboxes", sa.Column("unbound_at", sa.DateTime(timezone=True)))
    op.create_index(
        "ix_mailboxes_forward_token", "mailboxes", ["forward_token"], unique=True
    )
    op.create_index(
        "uq_mailboxes_user_address_active",
        "mailboxes",
        ["user_id", "address"],
        unique=True,
        postgresql_where=sa.text("unbound_at IS NULL"),
    )

    # emails：会话、摘要、去重指纹与已读状态。
    op.add_column("emails", sa.Column("thread_id", sa.String(length=255)))
    op.add_column(
        "emails",
        sa.Column(
            "snippet",
            sa.String(length=500),
            server_default=sa.text("''"),
            nullable=False,
        ),
    )
    op.add_column("emails", sa.Column("provider_labels", sa.JSON()))
    op.add_column(
        "emails",
        sa.Column(
            "is_read_in_provider",
            sa.Boolean(),
            server_default=sa.text("false"),
            nullable=False,
        ),
    )
    op.add_column("emails", sa.Column("body_ref", sa.String(length=500)))
    op.add_column("emails", sa.Column("fingerprint", sa.String(length=64)))
    op.create_index("ix_emails_fingerprint", "emails", ["fingerprint"], unique=False)
    op.create_unique_constraint(
        "uq_emails_mailbox_message",
        "emails",
        ["mailbox_id", "provider_message_id"],
    )

    # email_assessments：主题、提示词版本与耗时。
    op.add_column("email_assessments", sa.Column("topics", sa.JSON()))
    op.add_column(
        "email_assessments",
        sa.Column(
            "prompt_version",
            sa.String(length=50),
            server_default=sa.text("''"),
            nullable=False,
        ),
    )
    op.add_column(
        "email_assessments", sa.Column("latency_ms", sa.Integer(), nullable=True)
    )

    # email_actions：稍后提醒与关联日程。
    op.add_column(
        "email_actions", sa.Column("snooze_until", sa.DateTime(timezone=True))
    )
    op.add_column("email_actions", sa.Column("calendar_event_id", sa.String(length=36)))
    op.create_foreign_key(
        "fk_email_actions_calendar_event",
        "email_actions",
        "calendar_events",
        ["calendar_event_id"],
        ["id"],
        ondelete="SET NULL",
    )
    op.create_index(
        "ix_email_actions_calendar_event_id",
        "email_actions",
        ["calendar_event_id"],
        unique=False,
    )


def downgrade() -> None:
    """回滚产品级数据模型。"""
    op.drop_index("ix_email_actions_calendar_event_id", table_name="email_actions")
    op.drop_constraint(
        "fk_email_actions_calendar_event", "email_actions", type_="foreignkey"
    )
    op.drop_column("email_actions", "calendar_event_id")
    op.drop_column("email_actions", "snooze_until")

    op.drop_column("email_assessments", "latency_ms")
    op.drop_column("email_assessments", "prompt_version")
    op.drop_column("email_assessments", "topics")

    op.drop_constraint("uq_emails_mailbox_message", "emails", type_="unique")
    op.drop_index("ix_emails_fingerprint", table_name="emails")
    op.drop_column("emails", "fingerprint")
    op.drop_column("emails", "body_ref")
    op.drop_column("emails", "is_read_in_provider")
    op.drop_column("emails", "provider_labels")
    op.drop_column("emails", "snippet")
    op.drop_column("emails", "thread_id")

    op.drop_index("uq_mailboxes_user_address_active", table_name="mailboxes")
    op.drop_index("ix_mailboxes_forward_token", table_name="mailboxes")
    op.drop_column("mailboxes", "unbound_at")
    op.drop_column("mailboxes", "forward_token")
    op.drop_column("mailboxes", "last_error")
    op.drop_column("mailboxes", "sync_cursor")
    op.drop_column("mailboxes", "is_default")
    op.drop_column("mailboxes", "auth_type")
    op.drop_column("mailboxes", "display_name")

    op.drop_index("ix_users_apple_sub", table_name="users")
    op.drop_index("ix_users_wechat_openid", table_name="users")
    op.drop_column("users", "timezone")
    op.drop_column("users", "locale")
    op.drop_column("users", "apple_sub")
    op.drop_column("users", "wechat_openid")
    op.drop_column("users", "avatar_url")

    op.drop_table("assessment_topics")
    op.drop_table("verification_codes")
    op.drop_table("auth_sessions")
    op.drop_table("audit_logs")
    op.drop_table("consent_records")
    op.drop_table("profile_changes")
    op.drop_table("notifications")
    op.drop_table("calendar_events")
    op.drop_table("daily_digests")
    op.drop_table("devices")
    op.drop_table("profile_topics")
    op.drop_table("topics")
    op.drop_table("user_profiles")
