"""演示/模拟数据共用的清理逻辑。"""

from __future__ import annotations

from shared.db.models import (
    AssessmentTopic,
    AuditLog,
    AuthSession,
    CalendarEvent,
    ConsentRecord,
    DailyDigest,
    Device,
    Email,
    EmailAction,
    EmailAssessment,
    EmailAttachment,
    EmailFeedback,
    Mailbox,
    Notification,
    ProfileChange,
    ProfileTopic,
    User,
    UserPersona,
    UserProfile,
)
from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession


async def delete_user_data(session: AsyncSession, user_ids: tuple[str, ...]) -> None:
    """按外键依赖删除指定用户的全部业务数据。

    Args:
        session: 数据库会话。
        user_ids: 要清理的用户 ID。
    """
    mailbox_ids = select(Mailbox.id).where(Mailbox.user_id.in_(user_ids))
    email_ids = select(Email.id).where(Email.mailbox_id.in_(mailbox_ids))
    assessment_ids = select(EmailAssessment.id).where(EmailAssessment.email_id.in_(email_ids))

    await session.execute(
        delete(AssessmentTopic).where(AssessmentTopic.assessment_id.in_(assessment_ids))
    )
    await session.execute(delete(EmailAction).where(EmailAction.user_id.in_(user_ids)))
    await session.execute(delete(EmailFeedback).where(EmailFeedback.user_id.in_(user_ids)))
    await session.execute(delete(Notification).where(Notification.user_id.in_(user_ids)))
    await session.execute(delete(CalendarEvent).where(CalendarEvent.user_id.in_(user_ids)))
    await session.execute(delete(EmailAttachment).where(EmailAttachment.email_id.in_(email_ids)))
    await session.execute(delete(EmailAssessment).where(EmailAssessment.email_id.in_(email_ids)))
    await session.execute(delete(Email).where(Email.mailbox_id.in_(mailbox_ids)))
    await session.execute(delete(AuthSession).where(AuthSession.user_id.in_(user_ids)))
    await session.execute(delete(Device).where(Device.user_id.in_(user_ids)))
    await session.execute(delete(DailyDigest).where(DailyDigest.user_id.in_(user_ids)))
    await session.execute(delete(ProfileChange).where(ProfileChange.user_id.in_(user_ids)))
    await session.execute(delete(ConsentRecord).where(ConsentRecord.user_id.in_(user_ids)))
    await session.execute(delete(AuditLog).where(AuditLog.user_id.in_(user_ids)))
    await session.execute(delete(ProfileTopic).where(ProfileTopic.user_id.in_(user_ids)))
    await session.execute(delete(UserProfile).where(UserProfile.user_id.in_(user_ids)))
    await session.execute(delete(Mailbox).where(Mailbox.user_id.in_(user_ids)))
    await session.execute(delete(UserPersona).where(UserPersona.user_id.in_(user_ids)))
    await session.execute(delete(User).where(User.id.in_(user_ids)))
    await session.commit()
