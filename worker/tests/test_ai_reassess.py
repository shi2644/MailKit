"""历史邮件重判脚本的回归测试。"""

import asyncio
import copy
from datetime import UTC, datetime

from shared.db.models import Base, Email, EmailAssessment
from sqlalchemy import select
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine
from worker.app.ai.reassess import reassess_assessments
from worker.tests.ai_fixtures import VALID_ANALYSIS

RECEIVED_AT = datetime(2026, 11, 23, 9, 0, tzinfo=UTC)


async def _prepare():
    engine = create_async_engine("sqlite+aiosqlite:///:memory:")
    async with engine.begin() as connection:
        await connection.run_sync(
            Base.metadata.create_all,
            tables=[Email.__table__, EmailAssessment.__table__],
        )
    return engine, async_sessionmaker(engine, expire_on_commit=False)


async def _seed(
    session,
    *,
    subject: str = "讲座通知",
    summary: str = "通知一场讲座",
    sender_name: str = "",
    sender_address: str = "sender@example.com",
    raw_score: float = 0.55,
) -> tuple[Email, EmailAssessment]:
    """写入一条旧分档判定：raw_score=0.55 当时是 important。"""
    email = Email(
        mailbox_id="mailbox-1",
        provider_message_id="<m@qq>",
        subject=subject,
        sender_name=sender_name or None,
        sender_address=sender_address,
        received_at=RECEIVED_AT,
        body_text="正文",
    )
    session.add(email)
    await session.flush()

    data = copy.deepcopy(VALID_ANALYSIS)
    data["guess"]["summary"] = summary
    data["guess"]["missed_impact"]["score"] = raw_score
    data["source"]["from"] = {
        "name": sender_name or "发件人",
        "address": sender_address,
    }
    assessment = EmailAssessment(
        email_id=email.id,
        importance="important",
        score=int(round(raw_score * 100)),
        confidence=0.74,
        decision="digest",
        urgency="later",
        urgency_score=0.0,
        summary=summary,
        why_text="错过讲座",
        status="success",
        analysis_json=data,
        assessed_at=RECEIVED_AT,
    )
    session.add(assessment)
    email.analysis_json = data
    await session.commit()
    return email, assessment


def test_reassess_applies_three_level_mapping() -> None:
    async def run() -> None:
        engine, factory = await _prepare()
        async with factory() as session:
            email, _ = await _seed(session)

            stats = await reassess_assessments(session, dry_run=False)

            assert stats.processed == 1
            assert stats.changed == 1
            assert stats.boosted == 0
            assert stats.transitions == {("important", "normal"): 1}
            refreshed = await session.scalar(select(EmailAssessment))
            assert refreshed is not None
            assert refreshed.importance == "normal"
            assert refreshed.analysis_json["assessment"]["importance"] == "normal"
            assert refreshed.analysis_json["assessment"]["boost"] == 0
            stored_email = await session.get(Email, email.id)
            assert stored_email is not None
            assert stored_email.analysis_json["assessment"]["importance"] == "normal"
        await engine.dispose()

    asyncio.run(run())


def test_reassess_applies_course_boost() -> None:
    async def run() -> None:
        engine, factory = await _prepare()
        async with factory() as session:
            _, _ = await _seed(
                session,
                subject="期中考试安排",
                summary="期中考试安排",
                raw_score=0.65,
            )

            stats = await reassess_assessments(session, dry_run=False)

            assert stats.boosted == 1
            refreshed = await session.scalar(select(EmailAssessment))
            assert refreshed is not None
            assert refreshed.score == 80
            assert refreshed.importance == "important"
            assert refreshed.analysis_json["assessment"]["boost"] == 15
            assert (
                refreshed.analysis_json["assessment"]["boost_reason"]
                == "course_exam"
            )
        await engine.dispose()

    asyncio.run(run())


def test_reassess_dry_run_keeps_stored_values() -> None:
    async def run() -> None:
        engine, factory = await _prepare()
        async with factory() as session:
            await _seed(session)

            stats = await reassess_assessments(session, dry_run=True)

            assert stats.processed == 1
            assert stats.changed == 1
            assert stats.boosted == 0
            refreshed = await session.scalar(select(EmailAssessment))
            assert refreshed is not None
            assert refreshed.importance == "important"
            assert refreshed.score == 55
        await engine.dispose()

    asyncio.run(run())
