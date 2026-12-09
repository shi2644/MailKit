"""数据学习：开关、复核队列、金标准与评测入口测试。"""

from __future__ import annotations

import asyncio
import json
from datetime import UTC, datetime

from back.app.admin.learning_validator import validate_label_json
from back.app.admin.repositories.learning_repository import LearningRepository
from back.app.main import app
from shared.db.models import (
    Base,
    Email,
    EmailAssessment,
    Mailbox,
    User,
)
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine


def _label_json() -> dict[str, object]:
    """构造一份符合当前 schema 的最小金标准。"""
    return {
        "schema_version": "0.5",
        "source": {
            "folder": "INBOX",
            "file": "mail.eml",
            "format": "eml",
            "subject": "数据学习测试",
            "from": {"name": "老师", "address": "teacher@example.com"},
            "received_at": "2026-11-25T09:00:00+08:00",
        },
        "guess": {
            "complexity": {"level": "low", "score": 0.15},
            "summary": "通知事项",
            "schedule_summary": "通知事项",
            "times": [],
            "key_points": [
                {
                    "subject": "事项",
                    "status": None,
                    "location": None,
                    "materials": [],
                    "fee": None,
                    "channel": None,
                    "links": [],
                    "notes": [],
                    "confidence": 0.8,
                }
            ],
            "precautions": [],
            "speech": {
                "acts": ["告知"],
                "primary_act": "告知",
                "emotion": "中性",
                "intensity": "low",
                "confidence": 0.8,
                "evidence": [],
            },
            "intent": {"primary": "仅知会", "all": ["仅知会"], "confidence": 0.8},
            "is_event": False,
            "interest_points": None,
            "missed_impact": {
                "category": "无实质影响",
                "description": "没有实质影响",
                "score": 0.1,
            },
        },
        "overall_confidence": 0.8,
    }


async def _seed_email(session) -> str:
    """写入用户、邮箱、高影响邮件与研判记录。"""
    user = User(
        id="learning-user",
        login_email="learning@example.com",
        display_name="学习用户",
        status="active",
    )
    session.add(user)
    await session.flush()
    mailbox = Mailbox(
        user_id=user.id,
        provider="imap",
        address="learning-box@example.com",
        status="active",
    )
    session.add(mailbox)
    await session.flush()
    email = Email(
        mailbox_id=mailbox.id,
        provider_message_id="<learning@example.com>",
        subject="高影响报名通知",
        sender_name="老师",
        sender_address="teacher@example.com",
        received_at=datetime(2026, 11, 25, 1, 0, tzinfo=UTC),
        status="pending",
        body_text="请在截止前报名。",
        analysis_json=_label_json(),
    )
    session.add(email)
    await session.flush()
    session.add(
        EmailAssessment(
            email_id=email.id,
            importance="important",
            score=80,
            confidence=0.9,
            decision="push",
            summary="需要报名",
            why_text="有截止时间",
            analysis_json=_label_json(),
            model_version="test-model",
            prompt_version="email-analysis-0.5",
            status="success",
            assessed_at=datetime.now(UTC),
        )
    )
    await session.commit()
    return email.id


def test_learning_repository_flow() -> None:
    """关闭时不同步；开启后可复核、建金标准并创建评测。"""

    async def run() -> None:
        engine = create_async_engine("sqlite+aiosqlite:///:memory:")
        factory = async_sessionmaker(engine, expire_on_commit=False)
        async with engine.begin() as connection:
            await connection.run_sync(Base.metadata.create_all)
        async with factory() as session:
            repository = LearningRepository()
            setting = await repository.get_setting(session)
            assert setting.enabled is False
            email_id = await _seed_email(session)

            assert await repository.sync_review_queue(session) == 0
            await repository.set_enabled(session, True, "admin@example.com")
            assert await repository.sync_review_queue(session) == 1

            reviews = await repository.list_reviews(session)
            assert reviews[0].email_id == email_id
            assert reviews[0].reason == "high_impact"

            label = _label_json()
            assert validate_label_json(json.dumps(label))[1] is None
            confirmed = await repository.confirm_review(
                session,
                review_id=reviews[0].id,
                label_json=label,
                category="报名",
                keywords="报名,截止",
                admin_email="admin@example.com",
            )
            assert confirmed == email_id

            gold = await repository.list_gold(session)
            assert gold[0].status == "approved"
            assert gold[0].category == "报名"

            stats = await repository.stats(session)
            assert stats.pending_reviews == 0
            assert stats.gold_approved == 1

            run_row = await repository.create_evaluation_run(
                session, "admin@example.com"
            )
            assert run_row is not None
            assert run_row.status == "queued"
            assert run_row.total == 1

            await repository.set_enabled(session, False, "admin@example.com")
            assert (
                await repository.create_evaluation_run(session, "admin@example.com")
                is None
            )
        await engine.dispose()

    asyncio.run(run())


async def _seed_page_email() -> str:
    """给页面测试写入一封邮件与研判。"""
    async with app.state.test_session_factory() as session:
        mailbox = Mailbox(
            user_id="db-explorer-user",
            provider="imap",
            address="learning-page@example.com",
            status="active",
        )
        session.add(mailbox)
        await session.flush()
        email = Email(
            mailbox_id=mailbox.id,
            provider_message_id="<learning-page@example.com>",
            subject="页面金标准测试",
            sender_name="老师",
            sender_address="teacher@example.com",
            received_at=datetime(2026, 11, 25, 1, 0, tzinfo=UTC),
            status="pending",
            body_text="正文",
            analysis_json=_label_json(),
        )
        session.add(email)
        await session.flush()
        session.add(
            EmailAssessment(
                email_id=email.id,
                importance="important",
                score=80,
                confidence=0.9,
                decision="push",
                summary="通知",
                why_text="原因",
                analysis_json=_label_json(),
                model_version="test-model",
                prompt_version="email-analysis-0.5",
                status="success",
                assessed_at=datetime.now(UTC),
            )
        )
        await session.commit()
        return email.id


def test_learning_page_toggle_and_gold_form(db_client) -> None:
    """数据学习页可开关服务、保存金标准和发起评测。"""
    email_id = asyncio.run(_seed_page_email())

    page = db_client.get("/admin/learning")
    assert page.status_code == 200
    assert "数据学习" in page.text
    assert "服务已关闭" in page.text

    toggled = db_client.post("/admin/learning/toggle")
    assert toggled.status_code == 303
    page = db_client.get("/admin/learning")
    assert "服务运行中" in page.text

    saved = db_client.post(
        "/admin/learning/gold",
        data={
            "email_id": email_id,
            "category": "通知",
            "keywords": "通知,测试",
            "label_json": json.dumps(_label_json(), ensure_ascii=False),
            "status": "approved",
        },
    )
    assert saved.status_code == 303
    page = db_client.get("/admin/learning")
    assert "页面金标准测试" in page.text
    assert "已确认" in page.text

    queued = db_client.post("/admin/learning/evaluations")
    assert queued.status_code == 303
    assert "evaluation_queued" in queued.headers["location"]
