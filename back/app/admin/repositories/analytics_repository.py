"""管理后台查询与标注写入。

按产品要求，后台展示完整邮件、用户与画像数据（不脱敏），
用于人工检查 AI 邮件处理流程与服务质量。
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from datetime import UTC, date, datetime, time, timedelta
from zoneinfo import ZoneInfo

from back.app.admin.sanitizer import sanitize_email_html
from back.app.admin.view_models import (
    ActionRow,
    AnalysisDetail,
    AnalysisRow,
    AnnotationRow,
    AssessmentRow,
    AttachmentContent,
    AttachmentRow,
    AuditLogRow,
    AuthSessionRow,
    CalendarEventRow,
    ConsentRow,
    DashboardStats,
    DeviceRow,
    DigestRow,
    EvaluationRow,
    FeedbackRow,
    MailboxRow,
    NotificationRow,
    PersonaRow,
    ProfileFactRow,
    ProfileRow,
    TopicWeightRow,
    UserDetail,
    UserRow,
)
from shared.db.models import (
    AnalysisAnnotation,
    AnalysisEvaluation,
    AuditLog,
    AuthSession,
    CalendarEvent,
    ConsentRecord,
    DailyDigest,
    Device,
    Email,
    EmailAction,
    EmailAnalysisCache,
    EmailAssessment,
    EmailAttachment,
    EmailFeedback,
    Mailbox,
    Notification,
    ProfileFact,
    ProfileTopic,
    SelfCheckRun,
    SystemAlert,
    Topic,
    User,
    UserPersona,
    UserProfile,
)
from sqlalchemy import func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.sql import Select

LOW_CONFIDENCE_THRESHOLD = 0.6
IMAGE_CONTENT_TYPES = {
    "image/png",
    "image/jpeg",
    "image/gif",
    "image/webp",
}


@dataclass(frozen=True)
class AnalysisFilters:
    """邮件分析列表筛选条件。"""

    user_id: str | None = None
    decision: str | None = None
    importance: str | None = None
    urgency: str | None = None
    status: str | None = None
    feedback: str | None = None
    q: str | None = None
    date_from: date | None = None
    date_to: date | None = None
    limit: int = 50
    offset: int = 0
    sort: str = "received_at"
    descending: bool = True


class AnalyticsRepository:
    """管理后台只读查询。"""

    async def get_dashboard_stats(self, session: AsyncSession) -> DashboardStats:
        """获取仪表盘统计。

        指标与当前数据库对齐：只统计真实产出的数据（成功研判、缓存、
        自检/告警、日程等），不再展示没有数据来源的通知/摘要/画像计数。

        Args:
            session: 数据库会话。

        Returns:
            用户/邮箱/邮件/研判/缓存/告警等计数与最近分析。
        """
        beijing = ZoneInfo("Asia/Shanghai")
        today_start = (
            datetime.now(beijing)
            .replace(hour=0, minute=0, second=0, microsecond=0)
            .astimezone(UTC)
        )
        checks_since = datetime.now(UTC) - timedelta(hours=24)

        users = await self._count(session, select(func.count()).select_from(User))
        mailboxes = await self._count(session, select(func.count()).select_from(Mailbox))
        emails = await self._count(session, select(func.count()).select_from(Email))
        today_emails = await self._count(
            session,
            select(func.count())
            .select_from(Email)
            .where(Email.received_at >= today_start),
        )
        calendar_events = await self._count(
            session, select(func.count()).select_from(CalendarEvent)
        )
        email_schedules = await self._count(
            session,
            select(func.count())
            .select_from(CalendarEvent)
            .where(CalendarEvent.source == "email"),
        )
        pending = await self._count(
            session,
            select(func.count()).select_from(Email).where(Email.status == "pending"),
        )
        unassessed = await self._count(
            session,
            select(func.count())
            .select_from(Email)
            .where(Email.analysis_source.is_(None)),
        )
        important = await self._count(
            session,
            select(func.count())
            .select_from(EmailAssessment)
            .where(
                EmailAssessment.status == "success",
                EmailAssessment.importance == "important",
            ),
        )
        low_confidence = await self._count(
            session,
            select(func.count())
            .select_from(EmailAssessment)
            .where(
                EmailAssessment.status == "success",
                EmailAssessment.confidence < LOW_CONFIDENCE_THRESHOLD,
            ),
        )
        assessments = await self._count(
            session,
            select(func.count())
            .select_from(EmailAssessment)
            .where(EmailAssessment.status == "success"),
        )
        assessments_failed = await self._count(
            session,
            select(func.count())
            .select_from(EmailAssessment)
            .where(EmailAssessment.status == "failed"),
        )

        decision_rows = (
            await session.execute(
                select(EmailAssessment.decision, func.count())
                .where(EmailAssessment.status == "success")
                .group_by(EmailAssessment.decision)
            )
        ).all()
        decision_counts = tuple(
            (str(decision), int(count)) for decision, count in decision_rows
        )

        cache_entries = await self._count(
            session, select(func.count()).select_from(EmailAnalysisCache)
        )
        cache_hits = int(
            await session.scalar(
                select(func.coalesce(func.sum(EmailAnalysisCache.hit_count), 0))
            )
            or 0
        )
        active_alerts = await self._count(
            session,
            select(func.count())
            .select_from(SystemAlert)
            .where(SystemAlert.status == "active"),
        )
        checks_24h = await self._count(
            session,
            select(func.count())
            .select_from(SelfCheckRun)
            .where(SelfCheckRun.checked_at >= checks_since),
        )

        recent, _ = await self.list_analyses(session, AnalysisFilters(limit=8))

        return DashboardStats(
            users=users,
            mailboxes=mailboxes,
            emails=emails,
            today_emails=today_emails,
            pending=pending,
            calendar_events=calendar_events,
            email_schedules=email_schedules,
            assessments=assessments,
            assessments_failed=assessments_failed,
            unassessed=unassessed,
            important=important,
            low_confidence=low_confidence,
            cache_entries=cache_entries,
            cache_hits=cache_hits,
            active_alerts=active_alerts,
            checks_24h=checks_24h,
            decision_counts=decision_counts,
            recent=tuple(recent),
        )

    async def list_users(
        self,
        session: AsyncSession,
        q: str | None = None,
        limit: int = 50,
        sort: str = "created_at",
        descending: bool = True,
    ) -> list[UserRow]:
        """查询用户列表。

        Args:
            session: 数据库会话。
            q: 邮箱/昵称模糊搜索。
            limit: 最大返回条数。
            sort: 排序键（created_at / last_login_at / login_email /
                display_name / mailbox_count / analysis_count）。
            descending: 是否降序。

        Returns:
            用户列表行，含邮箱、画像与邮件计数。
        """
        mailbox_count = (
            select(func.count(Mailbox.id))
            .where(Mailbox.user_id == User.id)
            .correlate(User)
            .scalar_subquery()
        )
        persona_count = (
            select(func.count(UserPersona.id))
            .where(UserPersona.user_id == User.id)
            .correlate(User)
            .scalar_subquery()
        )
        analysis_count = (
            select(func.count(Email.id))
            .select_from(Email)
            .join(Mailbox, Email.mailbox_id == Mailbox.id)
            .where(Mailbox.user_id == User.id)
            .correlate(User)
            .scalar_subquery()
        )

        sort_columns = {
            "created_at": User.created_at,
            "last_login_at": User.last_login_at,
            "login_email": User.login_email,
            "display_name": User.display_name,
            "mailbox_count": mailbox_count,
            "analysis_count": analysis_count,
        }
        sort_column = sort_columns.get(sort, User.created_at)
        if sort in {"last_login_at", "display_name"}:
            # 空值始终排在最后，避免「从未登录」占满第一页。
            order = (
                sort_column.desc().nullslast()
                if descending
                else sort_column.asc().nullslast()
            )
        else:
            order = sort_column.desc() if descending else sort_column.asc()

        stmt = (
            select(
                User,
                mailbox_count.label("mailbox_count"),
                persona_count.label("persona_count"),
                analysis_count.label("analysis_count"),
            )
            .order_by(order, User.created_at.desc())
            .limit(limit)
        )
        if q and q.strip():
            pattern = f"%{q.strip()}%"
            stmt = stmt.where(
                or_(
                    User.login_email.ilike(pattern),
                    User.display_name.ilike(pattern),
                )
            )

        rows = (await session.execute(stmt)).all()
        persona_map = await self._persona_names_by_user(session, [user.id for user, *_ in rows])
        return [
            self._user_row(
                user,
                int(mailboxes),
                int(personas),
                int(analyses),
                persona_map.get(user.id, ()),
            )
            for user, mailboxes, personas, analyses in rows
        ]

    async def get_user_detail(
        self,
        session: AsyncSession,
        user_id: str,
    ) -> UserDetail | None:
        """查询单个用户及其画像、邮箱、最近分析。

        Args:
            session: 数据库会话。
            user_id: 用户 ID。

        Returns:
            用户详情；不存在时返回 None。
        """
        user = await session.get(User, user_id)
        if user is None:
            return None

        mailbox_count = await self._count(
            session,
            select(func.count()).select_from(Mailbox).where(Mailbox.user_id == user_id),
        )
        persona_count = await self._count(
            session,
            select(func.count()).select_from(UserPersona).where(UserPersona.user_id == user_id),
        )
        analysis_count = await self._count(
            session,
            select(func.count())
            .select_from(Email)
            .join(Mailbox, Email.mailbox_id == Mailbox.id)
            .where(Mailbox.user_id == user_id),
        )
        personas = await self._list_personas(session, user_id)
        mailboxes = (
            (
                await session.execute(
                    select(Mailbox)
                    .where(Mailbox.user_id == user_id)
                    .order_by(Mailbox.created_at.asc())
                )
            )
            .scalars()
            .all()
        )
        profile = await session.get(UserProfile, user_id)
        topic_rows = (
            await session.execute(
                select(ProfileTopic, Topic)
                .join(Topic, Topic.code == ProfileTopic.topic_code)
                .where(ProfileTopic.user_id == user_id)
                .order_by(Topic.sort_order.asc())
            )
        ).all()
        calendar_rows = (
            await session.execute(
                select(CalendarEvent, Email.subject)
                .outerjoin(Email, Email.id == CalendarEvent.source_email_id)
                .where(CalendarEvent.user_id == user_id)
                .order_by(CalendarEvent.start_at.desc())
                .limit(10)
            )
        ).all()
        digests = (
            (
                await session.execute(
                    select(DailyDigest)
                    .where(DailyDigest.user_id == user_id)
                    .order_by(DailyDigest.date.desc())
                    .limit(7)
                )
            )
            .scalars()
            .all()
        )
        notifications = (
            (
                await session.execute(
                    select(Notification)
                    .where(Notification.user_id == user_id)
                    .order_by(Notification.created_at.desc())
                    .limit(10)
                )
            )
            .scalars()
            .all()
        )
        devices = (
            (
                await session.execute(
                    select(Device)
                    .where(Device.user_id == user_id)
                    .order_by(Device.last_active_at.desc())
                )
            )
            .scalars()
            .all()
        )
        session_rows = (
            await session.execute(
                select(AuthSession, Device.platform)
                .outerjoin(Device, Device.id == AuthSession.device_id)
                .where(AuthSession.user_id == user_id)
                .order_by(AuthSession.created_at.desc())
                .limit(10)
            )
        ).all()
        consents = (
            (
                await session.execute(
                    select(ConsentRecord)
                    .where(ConsentRecord.user_id == user_id)
                    .order_by(ConsentRecord.created_at.desc())
                )
            )
            .scalars()
            .all()
        )
        audit_logs = (
            (
                await session.execute(
                    select(AuditLog)
                    .where(AuditLog.user_id == user_id)
                    .order_by(AuditLog.created_at.desc())
                    .limit(10)
                )
            )
            .scalars()
            .all()
        )
        recent, _ = await self.list_analyses(
            session,
            AnalysisFilters(user_id=user_id, limit=20),
        )

        return UserDetail(
            user=self._user_row(
                user,
                mailbox_count,
                persona_count,
                analysis_count,
                tuple(item.name for item in personas),
            ),
            personas=tuple(personas),
            profile=self._profile_row(profile) if profile is not None else None,
            topic_weights=tuple(
                TopicWeightRow(
                    code=link.topic_code,
                    name=topic.name,
                    category=topic.category,
                    weight=link.weight,
                    muted=link.muted,
                )
                for link, topic in topic_rows
            ),
            mailboxes=tuple(self._mailbox_row(mailbox) for mailbox in mailboxes),
            calendar_events=tuple(
                CalendarEventRow(
                    id=event.id,
                    title=event.title,
                    start_at=event.start_at,
                    end_at=event.end_at,
                    all_day=event.all_day,
                    location=event.location,
                    source=event.source,
                    status=event.status,
                    urgency=event.urgency,
                    source_email_id=event.source_email_id,
                    source_email_subject=subject,
                )
                for event, subject in calendar_rows
            ),
            digests=tuple(
                DigestRow(
                    date=item.date,
                    total_count=item.total_count,
                    pending_count=item.pending_count,
                    archived_count=item.archived_count,
                    event_count=item.event_count,
                    generated_at=item.generated_at,
                    read_at=item.read_at,
                )
                for item in digests
            ),
            notifications=tuple(
                NotificationRow(
                    id=item.id,
                    type=item.type,
                    title=item.title,
                    body=item.body,
                    status=item.status,
                    scheduled_at=item.scheduled_at,
                    sent_at=item.sent_at,
                    email_id=item.email_id,
                )
                for item in notifications
            ),
            devices=tuple(
                DeviceRow(
                    id=item.id,
                    platform=item.platform,
                    app_version=item.app_version,
                    timezone=item.timezone,
                    last_active_at=item.last_active_at,
                )
                for item in devices
            ),
            auth_sessions=tuple(
                AuthSessionRow(
                    id=item.id,
                    device_label=platform or "未知设备",
                    status=item.status,
                    expires_at=item.expires_at,
                    last_used_at=item.last_used_at,
                    created_at=item.created_at,
                )
                for item, platform in session_rows
            ),
            consents=tuple(
                ConsentRow(
                    consent_type=item.consent_type,
                    version=item.version,
                    granted_at=item.granted_at,
                    revoked_at=item.revoked_at,
                )
                for item in consents
            ),
            audit_logs=tuple(
                AuditLogRow(
                    event=item.event,
                    target=item.target,
                    result=item.result,
                    created_at=item.created_at,
                )
                for item in audit_logs
            ),
            recent_analyses=tuple(recent),
        )

    async def list_analyses(
        self,
        session: AsyncSession,
        filters: AnalysisFilters,
    ) -> tuple[list[AnalysisRow], int]:
        """查询邮件分析列表。

        Args:
            session: 数据库会话。
            filters: 筛选条件与分页。

        Returns:
            (当前页分析行, 总条数)。
        """
        limit = max(1, min(filters.limit, 100))
        feedback_type = self._latest_feedback_subquery()

        stmt = (
            select(
                Email,
                EmailAssessment,
                User,
                Mailbox,
                feedback_type.label("feedback_type"),
            )
            .join(EmailAssessment, EmailAssessment.email_id == Email.id)
            .join(Mailbox, Mailbox.id == Email.mailbox_id)
            .join(User, User.id == Mailbox.user_id)
        )
        stmt = self._apply_filters(stmt, filters)
        sort_columns = {
            "received_at": Email.received_at,
            "score": EmailAssessment.score,
            "confidence": EmailAssessment.confidence,
            "importance": EmailAssessment.importance,
            "decision": EmailAssessment.decision,
            "subject": Email.subject,
            "sender": Email.sender_name,
            "user": User.login_email,
        }
        sort_column = sort_columns.get(filters.sort, Email.received_at)
        order = sort_column.desc() if filters.descending else sort_column.asc()
        if filters.sort != "received_at":
            # 排序值相同时保持时间倒序，分页更稳定。
            stmt = stmt.order_by(order, Email.received_at.desc())
        else:
            stmt = stmt.order_by(order)
        stmt = stmt.limit(limit).offset(filters.offset)

        count_stmt = (
            select(func.count())
            .select_from(Email)
            .join(EmailAssessment, EmailAssessment.email_id == Email.id)
            .join(Mailbox, Mailbox.id == Email.mailbox_id)
            .join(User, User.id == Mailbox.user_id)
        )
        count_stmt = self._apply_filters(count_stmt, filters)
        total = await self._count(session, count_stmt)

        rows = (await session.execute(stmt)).all()
        items = [
            self._analysis_row(email, assessment, user, mailbox, feedback)
            for email, assessment, user, mailbox, feedback in rows
        ]
        return items, total

    async def get_analysis_detail(
        self,
        session: AsyncSession,
        email_id: str,
    ) -> AnalysisDetail | None:
        """查询单封邮件的完整详情：原文、附件、画像与研判。

        Args:
            session: 数据库会话。
            email_id: 邮件 ID。

        Returns:
            分析详情；不存在时返回 None。
        """
        stmt = (
            select(Email, EmailAssessment, Mailbox, User)
            .join(Mailbox, Mailbox.id == Email.mailbox_id)
            .join(User, User.id == Mailbox.user_id)
            .outerjoin(EmailAssessment, EmailAssessment.email_id == Email.id)
            .where(Email.id == email_id)
        )
        row = (await session.execute(stmt)).first()
        if row is None:
            return None

        email, assessment, mailbox, user = row
        attachments = (
            (
                await session.execute(
                    select(EmailAttachment)
                    .where(EmailAttachment.email_id == email_id)
                    .order_by(EmailAttachment.created_at.asc())
                )
            )
            .scalars()
            .all()
        )
        feedback_rows = (
            (
                await session.execute(
                    select(EmailFeedback)
                    .where(EmailFeedback.email_id == email_id)
                    .order_by(EmailFeedback.created_at.desc())
                )
            )
            .scalars()
            .all()
        )
        action_rows = (
            (
                await session.execute(
                    select(EmailAction)
                    .where(EmailAction.email_id == email_id)
                    .order_by(EmailAction.created_at.desc())
                )
            )
            .scalars()
            .all()
        )
        annotation_rows = (
            (
                await session.execute(
                    select(AnalysisAnnotation)
                    .where(AnalysisAnnotation.email_id == email_id)
                    .order_by(AnalysisAnnotation.created_at.desc())
                )
            )
            .scalars()
            .all()
        )
        evaluation_rows = (
            (
                await session.execute(
                    select(AnalysisEvaluation)
                    .where(AnalysisEvaluation.email_id == email_id)
                    .order_by(AnalysisEvaluation.created_at.desc())
                )
            )
            .scalars()
            .all()
        )
        personas = await self._list_personas(session, user.id)
        profile = await session.get(UserProfile, user.id)
        topic_rows = (
            await session.execute(
                select(ProfileTopic, Topic)
                .join(Topic, Topic.code == ProfileTopic.topic_code)
                .where(ProfileTopic.user_id == user.id)
                .order_by(Topic.sort_order.asc())
            )
        ).all()
        fact_rows = (
            await session.execute(
                select(ProfileFact)
                .where(
                    ProfileFact.user_id == user.id,
                    ProfileFact.status == "active",
                )
                .order_by(
                    ProfileFact.category.asc(),
                    ProfileFact.key.asc(),
                    ProfileFact.updated_at.desc(),
                )
            )
        ).scalars().all()

        assessment_row = None
        if assessment is not None:
            derived_steps = self._derive_reasoning_steps(assessment, email)
            assessment_row = AssessmentRow(
                importance=assessment.importance,
                urgency=assessment.urgency,
                urgency_score=assessment.urgency_score,
                topics=tuple(str(item) for item in (assessment.topics or [])),
                score=assessment.score,
                confidence=assessment.confidence,
                decision=assessment.decision,
                summary=assessment.summary,
                why_text=assessment.why_text,
                reasons=assessment.reasons,
                extracted=assessment.extracted,
                analysis_json=assessment.analysis_json,
                reasoning_steps=assessment.reasoning_steps or derived_steps,
                model_version=assessment.model_version,
                prompt_version=assessment.prompt_version,
                latency_ms=assessment.latency_ms,
                status=assessment.status,
                assessed_at=assessment.assessed_at,
            )

        recipients = email.recipients or []
        return AnalysisDetail(
            email_id=email.id,
            user_id=user.id,
            user_email=user.login_email,
            user_display_name=user.display_name or user.login_email,
            mailbox_provider=mailbox.provider,
            mailbox_address=mailbox.address,
            subject=email.subject or "（无主题）",
            sender=self._format_sender(email),
            recipients=tuple(str(item) for item in recipients),
            received_at=email.received_at,
            status=email.status,
            body_text=email.body_text or "",
            body_html=sanitize_email_html(email.body_html),
            body_sha256=email.body_sha256,
            analysis_source=email.analysis_source,
            archive_reason_text=email.archive_reason_text,
            attachments=tuple(self._attachment_row(item) for item in attachments),
            personas=tuple(personas),
            profile=self._profile_row(profile) if profile is not None else None,
            profile_topics=tuple(
                TopicWeightRow(
                    code=link.topic_code,
                    name=topic.name,
                    category=topic.category,
                    weight=link.weight,
                    muted=link.muted,
                )
                for link, topic in topic_rows
            ),
            profile_facts=tuple(
                ProfileFactRow(
                    category=fact.category,
                    key=fact.key,
                    value=self._fact_value(fact.value),
                    polarity=fact.polarity,
                    strength=fact.strength,
                    status=fact.status,
                    updated_at=fact.updated_at,
                )
                for fact in fact_rows
            ),
            assessment=assessment_row,
            feedback=tuple(
                FeedbackRow(
                    feedback_type=item.feedback_type,
                    note=item.note,
                    created_at=item.created_at,
                )
                for item in feedback_rows
            ),
            actions=tuple(
                ActionRow(action=item.action, created_at=item.created_at) for item in action_rows
            ),
            annotations=tuple(
                AnnotationRow(
                    id=item.id,
                    suggestion=item.suggestion,
                    admin_email=item.admin_email,
                    analysis_json=item.analysis_json,
                    model_version=item.model_version,
                    prompt_version=item.prompt_version,
                    created_at=item.created_at,
                )
                for item in annotation_rows
            ),
            evaluations=tuple(
                EvaluationRow(
                    id=item.id,
                    admin_email=item.admin_email,
                    overall_rating=item.overall_rating,
                    ratings=dict(item.ratings or {}),
                    tags=tuple(str(tag) for tag in (item.tags or [])),
                    comment=item.comment or "",
                    analysis_json=item.analysis_json,
                    model_version=item.model_version,
                    prompt_version=item.prompt_version,
                    created_at=item.created_at,
                )
                for item in evaluation_rows
            ),
        )

    async def create_analysis_annotation(
        self,
        session: AsyncSession,
        email_id: str,
        admin_email: str,
        suggestion: str,
    ) -> AnnotationRow | None:
        """保存一条研判改进建议，同时快照当前完整 JSON。

        Args:
            session: 数据库会话。
            email_id: 邮件 ID。
            admin_email: 提交建议的管理员邮箱。
            suggestion: 改进建议正文。

        Returns:
            新建的标注；邮件不存在时返回 None。
        """
        email = await session.get(Email, email_id)
        if email is None:
            return None
        assessment = await session.scalar(
            select(EmailAssessment).where(EmailAssessment.email_id == email_id)
        )
        annotation = AnalysisAnnotation(
            email_id=email_id,
            admin_email=admin_email.strip().lower()[:254],
            suggestion=suggestion.strip(),
            analysis_json=assessment.analysis_json if assessment else None,
            model_version=(assessment.model_version if assessment else "") or "",
            prompt_version=(assessment.prompt_version if assessment else "") or "",
        )
        session.add(annotation)
        await session.commit()
        await session.refresh(annotation)
        return AnnotationRow(
            id=annotation.id,
            suggestion=annotation.suggestion,
            admin_email=annotation.admin_email,
            analysis_json=annotation.analysis_json,
            model_version=annotation.model_version,
            prompt_version=annotation.prompt_version,
            created_at=annotation.created_at,
        )

    async def create_analysis_evaluation(
        self,
        session: AsyncSession,
        email_id: str,
        admin_email: str,
        *,
        overall_rating: int,
        ratings: dict[str, int],
        tags: list[str],
        comment: str,
    ) -> EvaluationRow | None:
        """保存一条结构化评价，并快照当前研判 JSON。"""
        email = await session.get(Email, email_id)
        if email is None:
            return None
        assessment = await session.scalar(
            select(EmailAssessment).where(EmailAssessment.email_id == email_id)
        )
        evaluation = AnalysisEvaluation(
            email_id=email_id,
            admin_email=admin_email.strip().lower()[:254],
            overall_rating=max(1, min(5, int(overall_rating))),
            ratings={
                key: max(1, min(5, int(value)))
                for key, value in ratings.items()
            },
            tags=sorted({str(tag).strip() for tag in tags if str(tag).strip()}),
            comment=comment.strip()[:5000],
            analysis_json=assessment.analysis_json if assessment else None,
            model_version=(assessment.model_version if assessment else "") or "",
            prompt_version=(assessment.prompt_version if assessment else "") or "",
        )
        session.add(evaluation)
        await session.commit()
        await session.refresh(evaluation)
        return EvaluationRow(
            id=evaluation.id,
            admin_email=evaluation.admin_email,
            overall_rating=evaluation.overall_rating,
            ratings=dict(evaluation.ratings or {}),
            tags=tuple(str(tag) for tag in (evaluation.tags or [])),
            comment=evaluation.comment or "",
            analysis_json=evaluation.analysis_json,
            model_version=evaluation.model_version,
            prompt_version=evaluation.prompt_version,
            created_at=evaluation.created_at,
        )

    async def get_attachment(
        self,
        session: AsyncSession,
        attachment_id: str,
    ) -> AttachmentContent | None:
        """读取附件二进制内容。

        Args:
            session: 数据库会话。
            attachment_id: 附件 ID。

        Returns:
            附件内容；不存在时返回 None。
        """
        attachment = await session.get(EmailAttachment, attachment_id)
        if attachment is None:
            return None

        return AttachmentContent(
            id=attachment.id,
            filename=attachment.filename or "attachment",
            content_type=attachment.content_type or "application/octet-stream",
            content=attachment.content,
        )

    async def _list_personas(
        self,
        session: AsyncSession,
        user_id: str,
    ) -> list[PersonaRow]:
        """查询用户全部角色画像。"""
        rows = (
            (
                await session.execute(
                    select(UserPersona)
                    .where(UserPersona.user_id == user_id)
                    .order_by(UserPersona.created_at.asc())
                )
            )
            .scalars()
            .all()
        )
        return [self._persona_row(item) for item in rows]

    @staticmethod
    async def _count(session: AsyncSession, stmt: Select) -> int:
        """执行 COUNT 查询。"""
        value = await session.scalar(stmt)
        return int(value or 0)

    @staticmethod
    def _latest_feedback_subquery() -> Select:
        """返回每封邮件最新一条反馈类型的相关子查询。"""
        return (
            select(EmailFeedback.feedback_type)
            .where(EmailFeedback.email_id == Email.id)
            .order_by(EmailFeedback.created_at.desc())
            .limit(1)
            .correlate(Email)
            .scalar_subquery()
        )

    @staticmethod
    def _apply_filters(stmt: Select, filters: AnalysisFilters) -> Select:
        """把筛选条件应用到查询。"""
        if filters.user_id:
            stmt = stmt.where(User.id == filters.user_id)
        if filters.decision:
            stmt = stmt.where(EmailAssessment.decision == filters.decision)
        if filters.importance:
            stmt = stmt.where(EmailAssessment.importance == filters.importance)
        if filters.urgency:
            stmt = stmt.where(EmailAssessment.urgency == filters.urgency)
        if filters.status:
            stmt = stmt.where(Email.status == filters.status)
        if filters.feedback == "with":
            stmt = stmt.where(
                select(EmailFeedback.id)
                .where(EmailFeedback.email_id == Email.id)
                .correlate(Email)
                .exists()
            )
        elif filters.feedback == "without":
            stmt = stmt.where(
                ~select(EmailFeedback.id)
                .where(EmailFeedback.email_id == Email.id)
                .correlate(Email)
                .exists()
            )
        if filters.q and filters.q.strip():
            pattern = f"%{filters.q.strip()}%"
            stmt = stmt.where(
                or_(
                    Email.subject.ilike(pattern),
                    Email.sender_address.ilike(pattern),
                    User.login_email.ilike(pattern),
                )
            )
        if filters.date_from:
            stmt = stmt.where(
                Email.received_at >= datetime.combine(filters.date_from, time.min, tzinfo=UTC)
            )
        if filters.date_to:
            stmt = stmt.where(
                Email.received_at <= datetime.combine(filters.date_to, time.max, tzinfo=UTC)
            )
        return stmt

    @staticmethod
    async def _persona_names_by_user(
        session: AsyncSession,
        user_ids: list[str],
    ) -> dict[str, tuple[str, ...]]:
        """批量查询用户画像名称，避免列表页 N+1。"""
        if not user_ids:
            return {}

        rows = (
            await session.execute(
                select(UserPersona.user_id, UserPersona.name)
                .where(UserPersona.user_id.in_(user_ids))
                .order_by(UserPersona.created_at.asc())
            )
        ).all()
        grouped: dict[str, list[str]] = {}
        for user_id, name in rows:
            grouped.setdefault(str(user_id), []).append(str(name))
        return {user_id: tuple(names) for user_id, names in grouped.items()}

    @staticmethod
    def _user_row(
        user: User,
        mailbox_count: int,
        persona_count: int,
        analysis_count: int,
        persona_names: tuple[str, ...] = (),
    ) -> UserRow:
        """把 User 转成列表行。"""
        return UserRow(
            id=user.id,
            login_email=user.login_email,
            display_name=user.display_name or user.login_email,
            status=user.status,
            onboarding_state=user.onboarding_state,
            mailbox_count=mailbox_count,
            analysis_count=analysis_count,
            persona_count=persona_count,
            persona_names=persona_names,
            last_login_at=user.last_login_at,
            created_at=user.created_at,
        )

    @staticmethod
    def _persona_row(persona: UserPersona) -> PersonaRow:
        """把 UserPersona 转成视图行。"""
        topics = persona.topics or []
        return PersonaRow(
            id=persona.id,
            name=persona.name,
            subtitle=persona.subtitle or "",
            description=persona.description or "",
            topics=tuple(str(topic) for topic in topics),
            priority=persona.priority,
            is_active=persona.is_active,
        )

    @staticmethod
    def _profile_row(profile: UserProfile) -> ProfileRow:
        """把全局画像转成视图行。"""
        return ProfileRow(
            identity_type=profile.identity_type,
            stage=profile.stage,
            major=profile.major,
            research_directions=tuple(str(item) for item in (profile.research_directions or [])),
            work_content=profile.work_content,
            personality=tuple(str(item) for item in (profile.personality or [])),
            mbti=profile.mbti,
            wants=tuple(str(item) for item in (profile.wants or [])),
            interests=tuple(str(item) for item in (profile.interests or [])),
            rhythms=tuple(str(item) for item in (profile.rhythms or [])),
            reminder_intensity=profile.reminder_intensity,
            status=profile.status,
            source=profile.source,
            version=profile.version,
            updated_at=profile.updated_at,
        )

    @staticmethod
    def _mailbox_row(mailbox: Mailbox) -> MailboxRow:
        """把 Mailbox 转成列表行。"""
        return MailboxRow(
            id=mailbox.id,
            provider=mailbox.provider,
            address=mailbox.address,
            status=mailbox.status,
            last_sync_at=mailbox.last_sync_at,
        )

    @staticmethod
    def _attachment_row(attachment: EmailAttachment) -> AttachmentRow:
        """把附件转成视图行。"""
        return AttachmentRow(
            id=attachment.id,
            filename=attachment.filename or "附件",
            content_type=attachment.content_type or "application/octet-stream",
            size_bytes=int(attachment.size_bytes or 0),
            is_image=(attachment.content_type or "") in IMAGE_CONTENT_TYPES,
        )

    def _analysis_row(
        self,
        email: Email,
        assessment: EmailAssessment,
        user: User,
        mailbox: Mailbox,
        feedback_type: str | None,
    ) -> AnalysisRow:
        """把查询结果转成分析列表行。"""
        return AnalysisRow(
            email_id=email.id,
            user_email=user.login_email,
            user_display_name=user.display_name or user.login_email,
            mailbox_provider=mailbox.provider,
            mailbox_address=mailbox.address,
            subject=email.subject or "（无主题）",
            sender=self._format_sender(email),
            received_at=email.received_at,
            decision=assessment.decision,
            importance=assessment.importance,
            urgency=assessment.urgency,
            urgency_score=assessment.urgency_score,
            topics=tuple(str(item) for item in (assessment.topics or [])),
            email_status=email.status,
            archive_reason_text=email.archive_reason_text,
            score=assessment.score,
            confidence=assessment.confidence,
            summary=assessment.summary,
            feedback_type=feedback_type,
            model_version=assessment.model_version,
            has_attachments=email.has_attachments,
        )

    @staticmethod
    def _derive_reasoning_steps(
        assessment: EmailAssessment,
        email: Email,
    ) -> list[dict[str, object]]:
        """从研判 JSON 还原可审计的推理步骤，不展示模型隐式思维链。"""
        data = assessment.analysis_json or {}
        guess = data.get("guess") if isinstance(data, dict) else None
        guess = guess if isinstance(guess, dict) else {}
        derived = data.get("assessment") if isinstance(data, dict) else None
        derived = derived if isinstance(derived, dict) else {}
        steps: list[dict[str, object]] = []

        intent = guess.get("intent") if isinstance(guess.get("intent"), dict) else {}
        primary = str(intent.get("primary") or "未识别")
        all_intents = intent.get("all") if isinstance(intent.get("all"), list) else []
        steps.append(
            {
                "title": "识别邮件意图",
                "detail": (
                    f"主要意图：{primary}"
                    + (
                        f"；同时包含：{'、'.join(str(i) for i in all_intents)}"
                        if all_intents
                        else ""
                    )
                ),
                "status": "done",
            }
        )

        times = guess.get("times") if isinstance(guess.get("times"), list) else []
        if times:
            details = []
            for item in times[:4]:
                if not isinstance(item, dict):
                    continue
                details.append(
                    " ".join(
                        str(part)
                        for part in (
                            item.get("type"),
                            item.get("start_date"),
                            item.get("start_time"),
                            item.get("end_date"),
                            item.get("end_time"),
                        )
                        if part
                    )
                )
            time_detail = "；".join(detail for detail in details if detail) or "存在时间线索"
        else:
            time_detail = "未发现明确时间"
        steps.append({"title": "提取时间与截止", "detail": time_detail, "status": "done"})

        impact = guess.get("missed_impact") if isinstance(guess.get("missed_impact"), dict) else {}
        impact_category = str(impact.get("category") or "未分类")
        impact_description = str(impact.get("description") or "未说明")
        steps.append(
            {
                "title": "判断错过影响",
                "detail": f"{impact_category}：{impact_description}",
                "status": "done",
            }
        )

        interest = (
            guess.get("interest_points")
            if isinstance(guess.get("interest_points"), dict)
            else {}
        )
        tags = interest.get("tags") if isinstance(interest.get("tags"), list) else []
        steps.append(
            {
                "title": "识别兴趣主题",
                "detail": (
                    f"分类：{interest.get('category') or '未分类'}"
                    + (f"；标签：{'、'.join(str(tag) for tag in tags[:8])}" if tags else "")
                ),
                "status": "done",
            }
        )

        steps.append(
            {
                "title": "计算四象限与分流",
                "detail": (
                    f"重要性 {assessment.importance}，评分 {assessment.score}；"
                    f"紧急性 {assessment.urgency}，紧急分数 {assessment.urgency_score:.2f}；"
                    f"分流 {assessment.decision}。"
                    + (
                        " 课程/考试/老师加分："
                        f"+{derived.get('boost')}（{derived.get('boost_reason')}）"
                        if derived.get("boost")
                        else ""
                    )
                ),
                "status": "done",
            }
        )
        return steps

    @staticmethod
    def _fact_value(value: object) -> str:
        """把画像事实值收敛成后台可读文本。"""
        if isinstance(value, str):
            return value
        return json.dumps(value, ensure_ascii=False)[:500]

    @staticmethod
    def _format_sender(email: Email) -> str:
        """格式化发件人；后台展示完整地址。"""
        if email.sender_name:
            return f"{email.sender_name} <{email.sender_address}>"
        return email.sender_address
