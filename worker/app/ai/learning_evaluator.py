"""数据学习回归评测：worker-ai 轮询排队任务并逐封对比金标准。"""

from __future__ import annotations

import asyncio
import logging
from datetime import UTC, datetime, timedelta
from typing import Any

from shared.db.models import (
    Email,
    EmailAttachment,
    GoldExample,
    LearningEvaluationResult,
    LearningEvaluationRun,
    LearningSetting,
)
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from worker.app.ai.analyzer import (
    PROMPT_VERSION,
    AnalysisError,
    analyze_email,
)
from worker.app.ai.few_shot import load_few_shot_examples
from worker.app.ai.metrics import aggregate_metrics, compare_analysis
from worker.app.ai.qr import decode_qr_links
from worker.app.core.config import WorkerSettings

logger = logging.getLogger(__name__)

POLL_SECONDS = 15
STATUS_QUEUED = "queued"
STATUS_RUNNING = "running"
STATUS_SUCCEEDED = "succeeded"
STATUS_FAILED = "failed"
STALE_RUN_MINUTES = 30


class LearningEvaluator:
    """轮询 learning_evaluation_runs 并执行回归评测。"""

    def __init__(
        self,
        settings: WorkerSettings,
        session_factory: async_sessionmaker[AsyncSession],
        poll_seconds: int = POLL_SECONDS,
    ) -> None:
        """初始化评测器。

        Args:
            settings: worker 配置（模型、语言等）。
            session_factory: 数据库会话工厂。
            poll_seconds: 轮询间隔秒数。
        """
        self._settings = settings
        self._session_factory = session_factory
        self._poll_seconds = poll_seconds

    async def run_forever(self) -> None:
        """持续轮询；单次失败只记录类型，不中断服务。"""
        while True:
            try:
                await self.poll_once()
            except asyncio.CancelledError:
                raise
            except Exception:
                logger.exception("learning_evaluation_poll_failed")
            await asyncio.sleep(self._poll_seconds)

    async def poll_once(self) -> None:
        """如果服务开启且存在排队任务，执行一次完整评测。"""
        async with self._session_factory() as session:
            setting = await session.get(LearningSetting, 1)
            if setting is None or not setting.enabled:
                return
            stale = await session.scalar(
                select(LearningEvaluationRun)
                .where(
                    LearningEvaluationRun.status == STATUS_RUNNING,
                    LearningEvaluationRun.started_at
                    < datetime.now(UTC) - timedelta(minutes=STALE_RUN_MINUTES),
                )
                .limit(1)
            )
            if stale is not None:
                stale.status = STATUS_FAILED
                stale.error = "评测超时或 worker 中断，请重新发起"
                stale.finished_at = datetime.now(UTC)
                await session.commit()
                logger.warning(
                    "learning_evaluation_stale",
                    extra={"run_id": stale.id},
                )
            run = await session.scalar(
                select(LearningEvaluationRun)
                .where(LearningEvaluationRun.status == STATUS_QUEUED)
                .order_by(LearningEvaluationRun.created_at.asc())
                .limit(1)
            )
            if run is None:
                return
            run.status = STATUS_RUNNING
            run.started_at = datetime.now(UTC)
            run.prompt_version = PROMPT_VERSION
            run.model_version = self._settings.llm_model
            run.completed = 0
            await session.commit()
            run_id = run.id
            golds = [
                (gold.id, gold.email_id, dict(gold.label_json))
                for gold in (
                    await session.scalars(
                        select(GoldExample)
                        .where(GoldExample.status == "approved")
                        .order_by(GoldExample.created_at.asc())
                    )
                ).all()
            ]
            run.total = len(golds)
            await session.commit()

        logger.info(
            "learning_evaluation_started",
            extra={"run_id": run_id, "total": len(golds)},
        )
        if not golds:
            await self._finish_run(
                run_id,
                status=STATUS_FAILED,
                completed=0,
                metrics=None,
                error="没有已确认的金标准",
            )
            return

        success_metrics: list[dict[str, Any]] = []
        completed = 0
        for gold_id, email_id, label_json in golds:
            if not await self._still_enabled():
                await self._finish_run(
                    run_id,
                    status=STATUS_FAILED,
                    completed=completed,
                    metrics=None,
                    error="数据学习服务已关闭，评测中止",
                )
                return

            metrics = await self._evaluate_one(
                run_id,
                gold_id,
                email_id,
                label_json,
            )
            if metrics is not None:
                success_metrics.append(metrics)
            completed += 1
            await self._update_progress(run_id, completed)
            logger.info(
                "learning_evaluation_progress",
                extra={"run_id": run_id, "completed": completed},
            )

        await self._finish_run(
            run_id,
            status=STATUS_SUCCEEDED if success_metrics else STATUS_FAILED,
            completed=completed,
            metrics=aggregate_metrics(success_metrics) if success_metrics else None,
            error=None if success_metrics else "所有金标准均评测失败",
        )
        logger.info(
            "learning_evaluation_finished",
            extra={"run_id": run_id, "succeeded": len(success_metrics)},
        )

    async def _still_enabled(self) -> bool:
        """评测过程中再次确认服务开关。"""
        async with self._session_factory() as session:
            setting = await session.get(LearningSetting, 1)
            return bool(setting and setting.enabled)

    async def _update_progress(self, run_id: str, completed: int) -> None:
        """更新已完成数量。"""
        async with self._session_factory() as session:
            run = await session.get(LearningEvaluationRun, run_id)
            if run is not None:
                run.completed = completed
                await session.commit()

    async def _finish_run(
        self,
        run_id: str,
        *,
        status: str,
        completed: int,
        metrics: dict[str, Any] | None,
        error: str | None,
    ) -> None:
        """写入评测最终状态。"""
        async with self._session_factory() as session:
            run = await session.get(LearningEvaluationRun, run_id)
            if run is None:
                return
            run.status = status
            run.completed = completed
            run.metrics = metrics
            run.error = error
            run.finished_at = datetime.now(UTC)
            await session.commit()

    async def _evaluate_one(
        self,
        run_id: str,
        gold_id: str,
        email_id: str,
        label_json: dict[str, Any],
    ) -> dict[str, Any] | None:
        """评测一封金标准；失败时写入 failed 结果并返回 None。"""
        async with self._session_factory() as session:
            email = await session.get(Email, email_id)
            if email is None:
                await self._save_result(
                    session,
                    run_id,
                    gold_id,
                    email_id,
                    status=STATUS_FAILED,
                    predicted=None,
                    gold_json=label_json,
                    metrics=None,
                    error="邮件不存在",
                )
                return None

            attachments = list(
                await session.scalars(
                    select(EmailAttachment).where(
                        EmailAttachment.email_id == email.id
                    )
                )
            )
            names = [
                attachment.filename
                for attachment in attachments
                if not attachment.content_id
            ]
            image_bytes = [
                attachment.content
                for attachment in attachments
                if (attachment.content_type or "").startswith("image/")
                and attachment.content
            ]
            qr_links = await asyncio.to_thread(
                decode_qr_links, image_bytes, email.body_html or ""
            )
            few_shot_examples = await load_few_shot_examples(
                session,
                email.subject or "",
                email.body_text or "",
                exclude_email_id=email.id,
            )
            sender = email.sender_name or email.sender_address or ""
            if email.sender_name and email.sender_address:
                sender = f"{email.sender_name} <{email.sender_address}>"
            received_at = email.received_at
            if received_at is not None and received_at.tzinfo is None:
                received_at = received_at.replace(tzinfo=UTC)

            try:
                result = await analyze_email(
                    self._settings,
                    subject=email.subject or "",
                    sender=sender,
                    received_at=received_at.isoformat() if received_at else "",
                    attachment_names=names,
                    body_text=email.body_text or "",
                    sender_name=email.sender_name,
                    sender_address=email.sender_address or "",
                    qr_links=qr_links,
                    few_shot_examples=few_shot_examples,
                )
            except AnalysisError as exc:
                await self._save_result(
                    session,
                    run_id,
                    gold_id,
                    email_id,
                    status=STATUS_FAILED,
                    predicted=None,
                    gold_json=label_json,
                    metrics=None,
                    error=type(exc).__name__,
                )
                return None

            metrics = compare_analysis(label_json, result.data)
            await self._save_result(
                session,
                run_id,
                gold_id,
                email_id,
                status="success",
                predicted=result.data,
                gold_json=label_json,
                metrics=metrics,
                error=None,
            )
            return metrics

    async def _save_result(
        self,
        session: AsyncSession,
        run_id: str,
        gold_id: str,
        email_id: str,
        *,
        status: str,
        predicted: dict[str, Any] | None,
        gold_json: dict[str, Any],
        metrics: dict[str, Any] | None,
        error: str | None,
    ) -> None:
        """写入单封评测结果，并保存当时的金标准快照。"""
        session.add(
            LearningEvaluationResult(
                run_id=run_id,
                gold_example_id=gold_id,
                email_id=email_id,
                status=status,
                predicted_json=predicted,
                gold_json=gold_json,
                metrics=metrics,
                error=error,
            )
        )
        await session.commit()
