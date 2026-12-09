"""AI 研判结果入库测试；使用内存 SQLite 与假研判函数。"""

import asyncio
import copy
from datetime import UTC, datetime

from shared.db.models import (
    Base,
    Email,
    EmailAnalysisCache,
    EmailAssessment,
    EmailAttachment,
    GoldExample,
    LearningSetting,
)
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine
from worker.app.ai.analyzer import AnalysisError, AnalysisResult
from worker.app.ai.pipeline import process_assessment
from worker.app.core.config import WorkerSettings
from worker.tests.ai_fixtures import VALID_ANALYSIS

BODY_HASH = "a" * 64
RECEIVED_AT = datetime(2026, 11, 23, 9, 0, tzinfo=UTC)


def _payload(email_id: str) -> dict[str, object]:
    return {
        "schema_version": 1,
        "email_id": email_id,
        "user_id": "user-1",
        "body_sha256": BODY_HASH,
        "requested_at": "2026-11-23T09:00:00+00:00",
    }


async def _prepare():
    engine = create_async_engine("sqlite+aiosqlite:///:memory:")
    async with engine.begin() as connection:
        await connection.run_sync(
            Base.metadata.create_all,
            tables=[
                Email.__table__,
                EmailAssessment.__table__,
                EmailAnalysisCache.__table__,
                EmailAttachment.__table__,
                LearningSetting.__table__,
                GoldExample.__table__,
            ],
        )
    return engine, async_sessionmaker(engine, expire_on_commit=False)


async def _seed_email(session, **overrides) -> Email:
    values = {
        "mailbox_id": "mailbox-1",
        "provider_message_id": "<m@qq>",
        "subject": "讲座通知",
        "sender_name": "Longfeng Forum",
        "sender_address": "longfeng@cuhk.edu.cn",
        "received_at": RECEIVED_AT,
        "body_text": "正文",
        "body_sha256": BODY_HASH,
        "status": "received",
    }
    values.update(overrides)
    email = Email(**values)
    session.add(email)
    await session.commit()
    return email


def _fake_analyzer(result: AnalysisResult | None, error: Exception | None):
    async def analyzer(settings, **kwargs):
        if error is not None:
            raise error
        assert result is not None
        return result

    return analyzer


def test_process_assessment_saves_result_and_cache() -> None:
    """成功路径：写研判记录、邮件分析 JSON 与缓存，并更新状态。"""

    async def run() -> None:
        engine, factory = await _prepare()
        async with factory() as session:
            email = await _seed_email(session)
            result = AnalysisResult(
                data=copy.deepcopy(VALID_ANALYSIS),
                model="test-model",
                latency_ms=12,
            )

            outcome = await process_assessment(
                _payload(email.id),
                session=session,
                settings=WorkerSettings(),
                analyzer=_fake_analyzer(result, None),
            )

            stored = await session.get(Email, email.id)
            assessment = await session.scalar(select(EmailAssessment))
            cache = await session.scalar(select(EmailAnalysisCache))

            assert outcome.status == "success"
            assert stored is not None
            assert stored.analysis_source == "ai"
            assert stored.analysis_json is not None
            assert stored.analysis_json["guess"]["summary"] == "通知一场讲座"
            assert stored.status == "pending"
            assert stored.body_sha256 == BODY_HASH
            assert assessment is not None
            assert assessment.status == "success"
            assert assessment.importance == "normal"
            assert assessment.score == 55
            assert assessment.decision == "digest"
            # 置信度直接取研判结果中的 overall_confidence（analyzer 负责复算）。
            assert assessment.confidence == 0.74
            assert assessment.model_version == "test-model"
            # 分析 JSON 保留 skill 原始输出，并带四象限派生结论。
            assert assessment.analysis_json is not None
            assert assessment.analysis_json["guess"] == VALID_ANALYSIS["guess"]
            assert assessment.analysis_json["assessment"] == {
                "importance": "normal",
                "score": 55,
                "urgency": "later",
                "urgency_score": 0.0,
                "decision": "digest",
                "boost": 0,
                "boost_reason": None,
            }
            assert cache is not None
            assert cache.body_sha256 == BODY_HASH
            assert cache.analysis is not None
        await engine.dispose()

    asyncio.run(run())


def test_process_assessment_records_failure() -> None:
    """失败路径：仍写入 failed 研判记录，不改动邮件分析字段。"""

    async def run() -> None:
        engine, factory = await _prepare()
        async with factory() as session:
            email = await _seed_email(session)

            outcome = await process_assessment(
                _payload(email.id),
                session=session,
                settings=WorkerSettings(),
                analyzer=_fake_analyzer(None, AnalysisError("boom")),
            )

            stored = await session.get(Email, email.id)
            assessment = await session.scalar(select(EmailAssessment))
            cache_count = await session.scalar(
                select(func.count()).select_from(EmailAnalysisCache)
            )

            assert outcome.status == "failed"
            assert stored is not None
            assert stored.analysis_source is None
            assert stored.analysis_json is None
            assert assessment is not None
            assert assessment.status == "failed"
            assert assessment.analysis_json is None
            assert cache_count == 0
        await engine.dispose()

    asyncio.run(run())


def test_process_assessment_skips_already_analyzed_email() -> None:
    """已有分析来源的邮件直接跳过，不再调用模型。"""

    async def run() -> None:
        engine, factory = await _prepare()
        async with factory() as session:
            email = await _seed_email(session, analysis_source="cache")
            calls = 0

            async def analyzer(settings, **kwargs):
                nonlocal calls
                calls += 1
                raise AssertionError("不应调用模型")

            outcome = await process_assessment(
                _payload(email.id),
                session=session,
                settings=WorkerSettings(),
                analyzer=analyzer,
            )

            assert outcome.status == "skipped"
            assert calls == 0
        await engine.dispose()

    asyncio.run(run())


def test_process_assessment_flattens_event_times_into_extracted() -> None:
    """多事件邮件：extracted.times 取顶层与各事件时间的并集。"""

    async def run() -> None:
        engine, factory = await _prepare()
        async with factory() as session:
            email = await _seed_email(session)
            data = copy.deepcopy(VALID_ANALYSIS)
            top_time = {
                "kind": "point",
                "type": "deadline",
                "start_date": "2026-12-01",
                "start_time": "17:00",
                "end_date": None,
                "end_time": None,
                "raw": "提交截止时间：12月1日 17:00",
                "confidence": 0.9,
            }
            data["guess"]["times"] = [top_time]
            event_time = {
                "kind": "point",
                "type": "payment",
                "start_date": "2026-12-05",
                "start_time": "23:59",
                "end_date": None,
                "end_time": None,
                "raw": "缴费截止时间：12月5日 23:59",
                "confidence": 0.9,
            }
            data["guess"]["events"] = [
                {
                    "summary": "宿舍网络续费",
                    "schedule_summary": "宿舍网络续费",
                    "times": [event_time],
                    "key_points": [],
                    "precautions": [],
                },
                {
                    "summary": "研究生论坛报名",
                    "schedule_summary": "研究生论坛报名",
                    "times": [],
                    "key_points": [],
                    "precautions": [],
                },
            ]
            result = AnalysisResult(data=data, model="test-model", latency_ms=12)

            await process_assessment(
                _payload(email.id),
                session=session,
                settings=WorkerSettings(),
                analyzer=_fake_analyzer(result, None),
            )

            assessment = await session.scalar(select(EmailAssessment))
            assert assessment is not None
            extracted = assessment.extracted
            assert extracted["times"] == [top_time, event_time]
            # 邮件原样保留完整研判 JSON（含 events），不丢信息。
            stored = await session.get(Email, email.id)
            assert stored is not None
            assert len(stored.analysis_json["guess"]["events"]) == 2
        await engine.dispose()

    asyncio.run(run())
