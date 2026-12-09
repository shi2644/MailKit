"""回归评测 worker 的端到端测试：排队任务 → 金标准 → 指标。"""

from __future__ import annotations

import asyncio
from copy import deepcopy
from datetime import UTC, datetime

from shared.db.models import (
    Base,
    Email,
    EmailAttachment,
    GoldExample,
    LearningEvaluationResult,
    LearningEvaluationRun,
    LearningSetting,
    Mailbox,
    User,
)
from sqlalchemy import select
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine
from worker.app.ai import learning_evaluator
from worker.app.ai.analyzer import AnalysisResult
from worker.app.core.config import WorkerSettings
from worker.tests.ai_fixtures import VALID_ANALYSIS


async def _prepare():
    """创建评测所需的内存库表。"""
    engine = create_async_engine("sqlite+aiosqlite:///:memory:")
    async with engine.begin() as connection:
        await connection.run_sync(
            Base.metadata.create_all,
            tables=[
                User.__table__,
                Mailbox.__table__,
                Email.__table__,
                EmailAttachment.__table__,
                LearningSetting.__table__,
                GoldExample.__table__,
                LearningEvaluationRun.__table__,
                LearningEvaluationResult.__table__,
            ],
        )
    return engine, async_sessionmaker(engine, expire_on_commit=False)


def test_evaluator_processes_queued_run(monkeypatch) -> None:
    """worker 应消费 queued 评测，写入指标并标记成功。"""

    async def fake_analyze(settings, **kwargs):
        return AnalysisResult(
            data=deepcopy(VALID_ANALYSIS), model="test-model", latency_ms=1
        )

    monkeypatch.setattr(learning_evaluator, "analyze_email", fake_analyze)

    async def run() -> None:
        engine, factory = await _prepare()
        async with factory() as session:
            user = User(login_email="learning@example.com", status="active")
            session.add(user)
            await session.flush()
            mailbox = Mailbox(
                user_id=user.id,
                provider="imap",
                address="learning@example.com",
                status="active",
            )
            session.add(mailbox)
            await session.flush()
            email = Email(
                mailbox_id=mailbox.id,
                provider_message_id="<eval@example.com>",
                subject="讲座通知",
                sender_name="Longfeng Forum",
                sender_address="longfeng@cuhk.edu.cn",
                received_at=datetime(2026, 11, 25, 1, 0, tzinfo=UTC),
                status="pending",
                body_text="正文",
            )
            session.add(email)
            await session.flush()
            session.add(
                GoldExample(
                    email_id=email.id,
                    label_json=deepcopy(VALID_ANALYSIS),
                    category="讲座",
                    keywords="讲座",
                    status="approved",
                    is_few_shot=False,
                    created_by="admin@example.com",
                )
            )
            session.add(LearningSetting(id=1, enabled=True))
            run_row = LearningEvaluationRun(
                status="queued", total=1, completed=0, created_by="admin@example.com"
            )
            session.add(run_row)
            await session.commit()
            run_id = run_row.id

        evaluator = learning_evaluator.LearningEvaluator(
            WorkerSettings(), factory, poll_seconds=1
        )
        await evaluator.poll_once()

        async with factory() as session:
            run_row = await session.get(LearningEvaluationRun, run_id)
            result = await session.scalar(select(LearningEvaluationResult))
            assert run_row is not None
            assert run_row.status == "succeeded"
            assert run_row.completed == 1
            assert run_row.metrics is not None
            assert run_row.metrics["overall_score"] == 1.0
            assert result is not None
            assert result.status == "success"
            assert result.metrics is not None
            assert result.metrics["schema_valid"] == 1.0
            assert result.gold_json == VALID_ANALYSIS
        await engine.dispose()

    asyncio.run(run())


def test_evaluator_skips_when_disabled() -> None:
    """服务关闭时不消费排队任务。"""

    async def run() -> None:
        engine, factory = await _prepare()
        async with factory() as session:
            session.add(LearningSetting(id=1, enabled=False))
            run_row = LearningEvaluationRun(
                status="queued", total=1, completed=0, created_by="admin@example.com"
            )
            session.add(run_row)
            await session.commit()
            run_id = run_row.id

        evaluator = learning_evaluator.LearningEvaluator(
            WorkerSettings(), factory, poll_seconds=1
        )
        await evaluator.poll_once()

        async with factory() as session:
            run_row = await session.get(LearningEvaluationRun, run_id)
            assert run_row is not None
            assert run_row.status == "queued"
        await engine.dispose()

    asyncio.run(run())
