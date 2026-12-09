"""数据学习：金标准、复核队列与回归评测的数据库读写。"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, datetime

from shared.db.models import (
    Email,
    EmailAssessment,
    GoldExample,
    LearningEvaluationResult,
    LearningEvaluationRun,
    LearningReviewItem,
    LearningSetting,
)
from sqlalchemy import func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

REVIEW_REASONS = ("failed", "high_impact", "low_confidence")
GOLD_STATUSES = ("draft", "approved", "archived")
HIGH_IMPACT_SCORE = 75
LOW_CONFIDENCE = 0.6


@dataclass(frozen=True)
class LearningSettingsView:
    """数据学习开关。"""

    enabled: bool
    updated_at: datetime | None
    updated_by: str | None


@dataclass(frozen=True)
class ReviewItemRow:
    """一条待复核邮件。"""

    id: str
    email_id: str
    subject: str
    sender: str
    received_at: datetime
    reason: str
    status: str
    current_json: dict[str, object] | None
    category: str
    keywords: str
    created_at: datetime


@dataclass(frozen=True)
class GoldExampleRow:
    """一条金标准样本。"""

    id: str
    email_id: str
    subject: str
    category: str
    keywords: str
    status: str
    is_few_shot: bool
    label_json: dict[str, object]
    created_at: datetime
    updated_at: datetime


@dataclass(frozen=True)
class GoldPrefill:
    """从邮件分析详情创建金标准时的预填数据。"""

    email_id: str
    subject: str
    sender: str
    current_json: dict[str, object] | None


@dataclass(frozen=True)
class EvaluationRunRow:
    """一次回归评测。"""

    id: str
    status: str
    prompt_version: str
    model_version: str
    total: int
    completed: int
    metrics: dict[str, object] | None
    error: str | None
    created_at: datetime
    started_at: datetime | None
    finished_at: datetime | None


@dataclass(frozen=True)
class EvaluationResultRow:
    """单封金标准的评测结果。"""

    id: str
    email_id: str
    subject: str
    status: str
    metrics: dict[str, object] | None
    error: str | None
    predicted_json: dict[str, object] | None
    gold_json: dict[str, object] | None


@dataclass(frozen=True)
class LearningStats:
    """数据学习概览数字。"""

    pending_reviews: int
    gold_total: int
    gold_approved: int
    few_shot_count: int
    latest_run: EvaluationRunRow | None


@dataclass(frozen=True)
class LearningRunDetail:
    """回归评测详情。"""

    run: EvaluationRunRow
    results: tuple[EvaluationResultRow, ...]


def _as_utc(value: datetime) -> datetime:
    """SQLite 读出的无时区时间按 UTC 处理。"""
    return value if value.tzinfo is not None else value.replace(tzinfo=UTC)


def _sender(email: Email) -> str:
    """格式化发件人。"""
    name = (email.sender_name or "").strip()
    address = (email.sender_address or "").strip()
    return f"{name} <{address}>" if name and address else (name or address or "—")


def _run_row(run: LearningEvaluationRun) -> EvaluationRunRow:
    """ORM 评测 → 视图。"""
    return EvaluationRunRow(
        id=run.id,
        status=run.status,
        prompt_version=run.prompt_version,
        model_version=run.model_version,
        total=run.total,
        completed=run.completed,
        metrics=run.metrics,
        error=run.error,
        created_at=_as_utc(run.created_at),
        started_at=_as_utc(run.started_at) if run.started_at else None,
        finished_at=_as_utc(run.finished_at) if run.finished_at else None,
    )


class LearningRepository:
    """数据学习领域查询与写入。"""

    async def get_setting(self, session: AsyncSession) -> LearningSetting:
        """读取全局开关；不存在时创建默认关闭的单行配置。"""
        setting = await session.get(LearningSetting, 1)
        if setting is None:
            setting = LearningSetting(id=1, enabled=False)
            session.add(setting)
            await session.commit()
            await session.refresh(setting)
        return setting

    async def set_enabled(
        self,
        session: AsyncSession,
        enabled: bool,
        admin_email: str,
    ) -> LearningSettingsView:
        """切换数据学习服务开关。"""
        setting = await self.get_setting(session)
        setting.enabled = enabled
        setting.updated_by = admin_email.strip().lower()[:254]
        await session.commit()
        await session.refresh(setting)
        return LearningSettingsView(
            enabled=setting.enabled,
            updated_at=(
                _as_utc(setting.updated_at) if setting.updated_at else None
            ),
            updated_by=setting.updated_by,
        )

    async def sync_review_queue(
        self,
        session: AsyncSession,
        limit: int = 100,
    ) -> int:
        """把高影响、低置信或失败邮件加入复核队列；服务关闭时不做任何事。"""
        setting = await self.get_setting(session)
        if not setting.enabled:
            return 0

        existing_reviews = set(
            (await session.scalars(select(LearningReviewItem.email_id))).all()
        )
        existing_gold = set(
            (await session.scalars(select(GoldExample.email_id))).all()
        )
        rows = (
            await session.execute(
                select(EmailAssessment, Email)
                .join(Email, Email.id == EmailAssessment.email_id)
                .where(
                    or_(
                        EmailAssessment.status == "failed",
                        EmailAssessment.score >= HIGH_IMPACT_SCORE,
                        EmailAssessment.confidence < LOW_CONFIDENCE,
                    )
                )
                .order_by(EmailAssessment.assessed_at.desc())
                .limit(limit * 3)
            )
        ).all()

        added = 0
        for assessment, email in rows:
            if added >= limit:
                break
            if email.id in existing_reviews or email.id in existing_gold:
                continue
            if assessment.status == "failed":
                reason = "failed"
            elif assessment.score >= HIGH_IMPACT_SCORE:
                reason = "high_impact"
            else:
                reason = "low_confidence"
            session.add(
                LearningReviewItem(
                    email_id=email.id,
                    reason=reason,
                    status="pending",
                    current_json=assessment.analysis_json or email.analysis_json,
                    category="",
                    keywords="",
                )
            )
            existing_reviews.add(email.id)
            added += 1
        if added:
            await session.commit()
        return added

    async def list_reviews(
        self,
        session: AsyncSession,
        *,
        status: str = "pending",
        limit: int = 20,
    ) -> list[ReviewItemRow]:
        """列出复核队列。"""
        rows = (
            await session.execute(
                select(LearningReviewItem, Email)
                .join(Email, Email.id == LearningReviewItem.email_id)
                .where(LearningReviewItem.status == status)
                .order_by(LearningReviewItem.created_at.desc())
                .limit(max(1, min(limit, 100)))
            )
        ).all()
        return [
            ReviewItemRow(
                id=item.id,
                email_id=item.email_id,
                subject=email.subject or "（无主题）",
                sender=_sender(email),
                received_at=_as_utc(email.received_at),
                reason=item.reason,
                status=item.status,
                current_json=item.current_json,
                category=item.category,
                keywords=item.keywords,
                created_at=_as_utc(item.created_at),
            )
            for item, email in rows
        ]

    async def list_gold(
        self,
        session: AsyncSession,
        *,
        limit: int = 100,
    ) -> list[GoldExampleRow]:
        """列出金标准样本。"""
        rows = (
            await session.execute(
                select(GoldExample, Email)
                .join(Email, Email.id == GoldExample.email_id)
                .order_by(GoldExample.updated_at.desc())
                .limit(max(1, min(limit, 200)))
            )
        ).all()
        return [
            GoldExampleRow(
                id=gold.id,
                email_id=gold.email_id,
                subject=email.subject or "（无主题）",
                category=gold.category,
                keywords=gold.keywords,
                status=gold.status,
                is_few_shot=gold.is_few_shot,
                label_json=gold.label_json,
                created_at=_as_utc(gold.created_at),
                updated_at=_as_utc(gold.updated_at),
            )
            for gold, email in rows
        ]

    async def get_prefill(
        self,
        session: AsyncSession,
        email_id: str,
    ) -> GoldPrefill | None:
        """读取邮件当前分析结果，供新增金标准表单预填。"""
        row = (
            await session.execute(
                select(Email, EmailAssessment)
                .outerjoin(
                    EmailAssessment, EmailAssessment.email_id == Email.id
                )
                .where(Email.id == email_id)
            )
        ).first()
        if row is None:
            return None
        email, assessment = row
        current = email.analysis_json
        if current is None and assessment is not None:
            current = assessment.analysis_json
        return GoldPrefill(
            email_id=email.id,
            subject=email.subject or "（无主题）",
            sender=_sender(email),
            current_json=current,
        )

    async def save_gold(
        self,
        session: AsyncSession,
        *,
        email_id: str,
        label_json: dict[str, object],
        category: str,
        keywords: str,
        status: str,
        is_few_shot: bool,
        admin_email: str,
    ) -> GoldExampleRow | None:
        """新增或更新一条金标准；邮件不存在时返回 None。"""
        email = await session.get(Email, email_id)
        if email is None:
            return None
        gold = await session.scalar(
            select(GoldExample).where(GoldExample.email_id == email_id)
        )
        if gold is None:
            gold = GoldExample(
                email_id=email_id,
                label_json=label_json,
                category=category.strip()[:50],
                keywords=keywords.strip()[:255],
                status=status if status in GOLD_STATUSES else "draft",
                is_few_shot=bool(is_few_shot and status == "approved"),
                created_by=admin_email.strip().lower()[:254],
            )
            session.add(gold)
        else:
            gold.label_json = label_json
            gold.category = category.strip()[:50]
            gold.keywords = keywords.strip()[:255]
            gold.status = status if status in GOLD_STATUSES else "draft"
            gold.is_few_shot = bool(is_few_shot and gold.status == "approved")
        await session.commit()
        await session.refresh(gold)
        return GoldExampleRow(
            id=gold.id,
            email_id=gold.email_id,
            subject=email.subject or "（无主题）",
            category=gold.category,
            keywords=gold.keywords,
            status=gold.status,
            is_few_shot=gold.is_few_shot,
            label_json=gold.label_json,
            created_at=_as_utc(gold.created_at),
            updated_at=_as_utc(gold.updated_at),
        )

    async def confirm_review(
        self,
        session: AsyncSession,
        *,
        review_id: str,
        label_json: dict[str, object],
        category: str,
        keywords: str,
        admin_email: str,
    ) -> str | None:
        """确认复核：写入/更新金标准并标记复核完成。"""
        item = await session.get(LearningReviewItem, review_id)
        if item is None:
            return None
        email = await session.get(Email, item.email_id)
        if email is None:
            return None
        gold = await session.scalar(
            select(GoldExample).where(GoldExample.email_id == item.email_id)
        )
        if gold is None:
            gold = GoldExample(
                email_id=item.email_id,
                label_json=label_json,
                category=category.strip()[:50],
                keywords=keywords.strip()[:255],
                status="approved",
                is_few_shot=False,
                created_by=admin_email.strip().lower()[:254],
            )
            session.add(gold)
        else:
            gold.label_json = label_json
            gold.category = category.strip()[:50]
            gold.keywords = keywords.strip()[:255]
            gold.status = "approved"
        item.status = "confirmed"
        item.label_json = label_json
        item.category = category.strip()[:50]
        item.keywords = keywords.strip()[:255]
        item.reviewed_by = admin_email.strip().lower()[:254]
        item.reviewed_at = datetime.now(UTC)
        await session.commit()
        return item.email_id

    async def reject_review(
        self,
        session: AsyncSession,
        *,
        review_id: str,
        admin_email: str,
    ) -> str | None:
        """驳回一条复核。"""
        item = await session.get(LearningReviewItem, review_id)
        if item is None:
            return None
        item.status = "rejected"
        item.reviewed_by = admin_email.strip().lower()[:254]
        item.reviewed_at = datetime.now(UTC)
        await session.commit()
        return item.email_id

    async def stats(self, session: AsyncSession) -> LearningStats:
        """概览数字。"""
        pending = await session.scalar(
            select(func.count())
            .select_from(LearningReviewItem)
            .where(LearningReviewItem.status == "pending")
        )
        gold_total = await session.scalar(
            select(func.count()).select_from(GoldExample)
        )
        gold_approved = await session.scalar(
            select(func.count())
            .select_from(GoldExample)
            .where(GoldExample.status == "approved")
        )
        few_shot = await session.scalar(
            select(func.count())
            .select_from(GoldExample)
            .where(
                GoldExample.status == "approved",
                GoldExample.is_few_shot.is_(True),
            )
        )
        latest = await session.scalar(
            select(LearningEvaluationRun)
            .order_by(LearningEvaluationRun.created_at.desc())
            .limit(1)
        )
        return LearningStats(
            pending_reviews=int(pending or 0),
            gold_total=int(gold_total or 0),
            gold_approved=int(gold_approved or 0),
            few_shot_count=int(few_shot or 0),
            latest_run=_run_row(latest) if latest is not None else None,
        )

    async def create_evaluation_run(
        self,
        session: AsyncSession,
        admin_email: str,
    ) -> EvaluationRunRow | None:
        """创建排队中的回归评测；服务关闭或没有已确认金标准时返回 None。"""
        setting = await self.get_setting(session)
        if not setting.enabled:
            return None
        total = await session.scalar(
            select(func.count())
            .select_from(GoldExample)
            .where(GoldExample.status == "approved")
        )
        if not total:
            return None
        run = LearningEvaluationRun(
            status="queued",
            total=int(total),
            completed=0,
            created_by=admin_email.strip().lower()[:254],
        )
        session.add(run)
        await session.commit()
        await session.refresh(run)
        return _run_row(run)

    async def list_runs(
        self,
        session: AsyncSession,
        *,
        limit: int = 10,
    ) -> list[EvaluationRunRow]:
        """按时间倒序列出评测。"""
        runs = (
            await session.scalars(
                select(LearningEvaluationRun)
                .order_by(LearningEvaluationRun.created_at.desc())
                .limit(max(1, min(limit, 50)))
            )
        ).all()
        return [_run_row(run) for run in runs]

    async def get_run_detail(
        self,
        session: AsyncSession,
        run_id: str,
    ) -> LearningRunDetail | None:
        """读取一次评测及逐封结果。"""
        run = await session.get(LearningEvaluationRun, run_id)
        if run is None:
            return None
        rows = (
            await session.execute(
                select(LearningEvaluationResult, Email, GoldExample)
                .join(Email, Email.id == LearningEvaluationResult.email_id)
                .join(
                    GoldExample,
                    GoldExample.id == LearningEvaluationResult.gold_example_id,
                )
                .where(LearningEvaluationResult.run_id == run_id)
                .order_by(LearningEvaluationResult.created_at.asc())
            )
        ).all()
        results = tuple(
            EvaluationResultRow(
                id=result.id,
                email_id=result.email_id,
                subject=email.subject or "（无主题）",
                status=result.status,
                metrics=result.metrics,
                error=result.error,
                predicted_json=result.predicted_json,
                gold_json=result.gold_json or gold.label_json,
            )
            for result, email, gold in rows
        )
        return LearningRunDetail(run=_run_row(run), results=results)
