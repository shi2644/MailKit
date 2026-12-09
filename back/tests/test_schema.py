"""产品级数据模型测试：表结构、外键与核心关联。"""

from __future__ import annotations

import asyncio
from datetime import UTC, date, datetime, timedelta

from shared.db.models import (
    AssessmentTopic,
    AuditLog,
    AuthSession,
    Base,
    CalendarEvent,
    ConsentRecord,
    DailyDigest,
    Device,
    Email,
    EmailAction,
    EmailAssessment,
    Mailbox,
    Notification,
    ProfileTopic,
    Topic,
    User,
    UserProfile,
)
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine


def test_product_schema_relations() -> None:
    """新建的表可以写入并保持外键关联。"""
    asyncio.run(_run())


async def _run() -> None:
    """在 SQLite 内存库中建表并插入一组关联数据。"""
    engine = create_async_engine("sqlite+aiosqlite:///:memory:")
    session_factory = async_sessionmaker(engine, expire_on_commit=False)

    async with engine.begin() as connection:
        await connection.run_sync(Base.metadata.create_all)

    async with session_factory() as session:
        now = datetime.now(UTC)
        session.add(
            User(
                id="u1",
                login_email="student@example.com",
                display_name="罗雨欣",
                status="active",
                onboarding_state="profile_done",
            )
        )
        session.add(
            UserProfile(
                user_id="u1",
                identity_type="student",
                stage="undergrad",
                major="信息管理",
                reminder_intensity="important_instant",
                status="active",
                source="onboarding",
                version=1,
            )
        )
        session.add(Topic(code="scholarship", name="奖学金通知", category="academic"))
        session.add(
            ProfileTopic(
                id="pt1",
                user_id="u1",
                topic_code="scholarship",
                weight=9,
                muted=False,
                source="onboarding",
            )
        )
        session.add(
            Mailbox(
                id="m1",
                user_id="u1",
                provider="imap",
                address="student@example.com",
                status="active",
                auth_type="imap",
                is_default=True,
            )
        )
        session.add(
            Email(
                id="e1",
                mailbox_id="m1",
                provider_message_id="p1",
                subject="奖学金评定材料提交",
                sender_address="teacher@example.com",
                received_at=now,
                status="pending",
                fingerprint="fp1",
            )
        )
        session.add(
            EmailAssessment(
                id="a1",
                email_id="e1",
                importance="important",
                score=86,
                confidence=0.91,
                decision="push",
                summary="需要提交材料",
                why_text="命中奖学金主题",
                topics=["scholarship"],
                model_version="test",
                prompt_version="p1",
                status="success",
            )
        )
        session.add(
            AssessmentTopic(id="at1", assessment_id="a1", topic_code="scholarship", weight=35)
        )
        session.add(
            CalendarEvent(
                id="ce1",
                user_id="u1",
                title="奖学金材料提交截止",
                start_at=now,
                end_at=now + timedelta(minutes=30),
                source="email",
                source_email_id="e1",
                status="confirmed",
                urgency="this_week",
            )
        )
        session.add(
            EmailAction(
                id="ea1",
                email_id="e1",
                user_id="u1",
                action="calendar_add",
                calendar_event_id="ce1",
            )
        )
        session.add(
            DailyDigest(
                id="dd1",
                user_id="u1",
                date=date(2026, 11, 12),
                total_count=1,
                pending_count=1,
            )
        )
        session.add(
            Notification(
                id="n1",
                user_id="u1",
                type="important_email",
                title="奖学金通知",
                body="请在截止前提交材料",
                email_id="e1",
                calendar_event_id="ce1",
                status="sent",
            )
        )
        session.add(
            Device(
                id="dev1",
                user_id="u1",
                platform="ios",
                push_token="token-1",
            )
        )
        session.add(
            AuthSession(
                id="s1",
                user_id="u1",
                device_id="dev1",
                refresh_token_hash="hash-1",
                status="active",
                expires_at=now + timedelta(days=30),
            )
        )
        session.add(
            ConsentRecord(
                id="c1",
                user_id="u1",
                consent_type="email_processing",
                version="1.0",
                granted_at=now,
            )
        )
        session.add(
            AuditLog(
                id="log1",
                user_id="u1",
                event="login",
                target="wechat",
                result="success",
            )
        )
        await session.commit()

        assert await session.get(UserProfile, "u1") is not None
        assert (await session.get(ProfileTopic, "pt1")).weight == 9
        assert (await session.get(CalendarEvent, "ce1")).source_email_id == "e1"
        assert (await session.get(EmailAction, "ea1")).calendar_event_id == "ce1"
        assert (await session.get(DailyDigest, "dd1")).total_count == 1
        assert (await session.get(Notification, "n1")).email_id == "e1"
        assert (await session.get(AuthSession, "s1")).device_id == "dev1"
        assert (await session.get(ConsentRecord, "c1")).consent_type == "email_processing"

        topic_count = await session.scalar(select(func.count()).select_from(Topic))
        assert topic_count == 1

    await engine.dispose()
