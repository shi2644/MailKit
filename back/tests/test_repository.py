"""管理后台只读查询测试。"""

from __future__ import annotations

import asyncio
from datetime import UTC, date, datetime, timedelta

from back.app.admin.repositories.analytics_repository import (
    AnalysisFilters,
    AnalyticsRepository,
)
from shared.db.models import (
    AuditLog,
    AuthSession,
    Base,
    CalendarEvent,
    ConsentRecord,
    DailyDigest,
    Device,
    Email,
    EmailAssessment,
    EmailAttachment,
    EmailFeedback,
    Mailbox,
    Notification,
    ProfileTopic,
    Topic,
    User,
    UserPersona,
    UserProfile,
)
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine


def test_analysis_queries_return_full_data_and_counts() -> None:
    """查询返回完整邮箱、画像、附件，并清洗邮件 HTML。"""
    asyncio.run(_run_analysis_queries())


async def _run_analysis_queries() -> None:
    """在 SQLite 内存库中准备数据并执行查询。"""
    engine = create_async_engine("sqlite+aiosqlite:///:memory:")
    session_factory = async_sessionmaker(engine, expire_on_commit=False)

    async with engine.begin() as connection:
        await connection.run_sync(Base.metadata.create_all)

    async with session_factory() as session:
        user = User(
            id="u1",
            login_email="student@example.com",
            display_name="罗雨欣",
            status="active",
            onboarding_state="profile_done",
        )
        session.add(user)
        await session.flush()

        session.add(
            UserPersona(
                id="p1",
                user_id="u1",
                name="学生",
                subtitle="本科在读",
                description="关注奖学金与教务通知。",
                topics=["奖学金通知", "教务与选课"],
                priority="high",
                is_active=True,
            )
        )
        session.add(
            UserProfile(
                user_id="u1",
                identity_type="student",
                stage="undergrad",
                major="信息管理",
                research_directions=["信息检索"],
                interests=["摄影"],
                rhythms=["morning"],
                reminder_intensity="important_instant",
                status="active",
                source="onboarding",
                version=2,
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

        mailbox = Mailbox(
            id="m1",
            user_id="u1",
            provider="imap",
            address="student@example.com",
            status="active",
        )
        session.add(mailbox)
        await session.flush()

        email = Email(
            id="e1",
            mailbox_id="m1",
            provider_message_id="p1",
            subject="奖学金评定材料提交",
            sender_name="张老师",
            sender_address="teacher@example.com",
            recipients=["student@example.com"],
            received_at=datetime.now(UTC),
            status="pending",
            has_attachments=True,
            body_text="请在截止前提交材料。",
            body_html=(
                '<p style="color:#333" onclick="alert(1)">请在截止前提交材料。</p>'
                "<script>alert(1)</script>"
                '<a href="javascript:alert(1)">链接</a>'
            ),
        )
        session.add(email)
        await session.flush()

        session.add(
            EmailAttachment(
                id="f1",
                email_id="e1",
                filename="申请表.txt",
                content_type="text/plain",
                size_bytes=6,
                content=b"hello",
            )
        )
        session.add(
            EmailAssessment(
                id="a1",
                email_id="e1",
                importance="important",
                score=80,
                confidence=0.9,
                decision="push",
                summary="需要在截止前提交材料。",
                why_text="命中奖学金主题，且有截止时间。",
                reasons=[{"type": "topic_match", "label": "奖学金通知", "weight": 35}],
                extracted={},
                reasoning_steps=[
                    {"key": "parse", "title": "解析邮件", "detail": "已解析", "status": "done"}
                ],
                analysis_json={
                    "schema_version": "0.5",
                    "guess": {"summary": "需要在截止前提交材料。"},
                },
                model_version="test-model",
                prompt_version="email-analysis-0.5",
                status="success",
                assessed_at=datetime.now(UTC),
            )
        )
        session.add(
            EmailFeedback(
                id="fb1",
                email_id="e1",
                user_id="u1",
                feedback_type="rescue",
                note="差点错过",
                created_at=datetime.now(UTC),
            )
        )
        now = datetime.now(UTC)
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
                status="sent",
            )
        )
        session.add(
            Device(
                id="dev1",
                user_id="u1",
                platform="ios",
                app_version="1.0.0",
                timezone="Asia/Shanghai",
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

        repository = AnalyticsRepository()
        items, total = await repository.list_analyses(session, AnalysisFilters())

        assert total == 1
        assert items[0].user_email == "student@example.com"
        assert items[0].sender == "张老师 <teacher@example.com>"
        assert items[0].decision == "push"
        assert items[0].has_attachments is True

        users = await repository.list_users(session)
        assert users[0].login_email == "student@example.com"
        assert users[0].mailbox_count == 1
        assert users[0].analysis_count == 1
        assert users[0].persona_count == 1
        assert users[0].persona_names == ("学生",)

        stats = await repository.get_dashboard_stats(session)
        assert stats.users == 1
        assert stats.mailboxes == 1
        assert stats.emails == 1
        assert stats.today_emails == 1
        assert stats.pending == 1
        assert stats.calendar_events == 1
        assert stats.email_schedules == 1
        assert stats.assessments == 1
        assert stats.assessments_failed == 0
        assert stats.unassessed == 1
        assert stats.important == 1
        assert stats.low_confidence == 0
        assert stats.cache_entries == 0
        assert stats.cache_hits == 0
        assert stats.active_alerts == 0
        assert stats.checks_24h == 0
        assert stats.decision_counts == (("push", 1),)

        detail = await repository.get_analysis_detail(session, "e1")
        assert detail is not None
        assert detail.user_id == "u1"
        assert detail.user_email == "student@example.com"
        assert detail.recipients == ("student@example.com",)
        assert detail.assessment is not None
        assert detail.assessment.model_version == "test-model"
        assert detail.assessment.reasoning_steps is not None
        assert detail.attachments[0].filename == "申请表.txt"
        assert detail.personas[0].name == "学生"
        assert "<script" not in detail.body_html
        assert "onclick" not in detail.body_html
        assert "javascript:" not in detail.body_html
        assert 'style="color:#333"' in detail.body_html

        created = await repository.create_analysis_annotation(
            session,
            "e1",
            "Admin@Example.com",
            "times 应补上报名截止时间。",
        )
        assert created is not None
        assert created.admin_email == "admin@example.com"
        detail = await repository.get_analysis_detail(session, "e1")
        assert detail is not None
        assert detail.annotations[0].suggestion == "times 应补上报名截止时间。"
        assert detail.annotations[0].prompt_version == "email-analysis-0.5"
        assert detail.annotations[0].analysis_json == {
            "schema_version": "0.5",
            "guess": {"summary": "需要在截止前提交材料。"},
        }

        attachment = await repository.get_attachment(session, "f1")
        assert attachment is not None
        assert attachment.content == b"hello"
        assert attachment.content_type == "text/plain"

        user_detail = await repository.get_user_detail(session, "u1")
        assert user_detail is not None
        assert user_detail.personas[0].topics == ("奖学金通知", "教务与选课")
        assert user_detail.mailboxes[0].address == "student@example.com"
        assert user_detail.profile is not None
        assert user_detail.profile.identity_type == "student"
        assert user_detail.profile.research_directions == ("信息检索",)
        assert user_detail.topic_weights[0].code == "scholarship"
        assert user_detail.topic_weights[0].weight == 9
        assert user_detail.calendar_events[0].title == "奖学金材料提交截止"
        assert user_detail.calendar_events[0].source_email_subject == "奖学金评定材料提交"
        assert user_detail.digests[0].total_count == 1
        assert user_detail.notifications[0].title == "奖学金通知"
        assert user_detail.devices[0].platform == "ios"
        assert user_detail.auth_sessions[0].device_label == "ios"
        assert user_detail.consents[0].consent_type == "email_processing"
        assert user_detail.audit_logs[0].event == "login"

    await engine.dispose()
