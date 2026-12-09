"""日程提醒与早晚报：生成通知、维护偏好、返回待投递列表。"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from datetime import UTC, date, datetime, time, timedelta
from zoneinfo import ZoneInfo

from shared.db.models import (
    CalendarEvent,
    ChatMessage,
    Email,
    EmailAssessment,
    Mailbox,
    Notification,
    ReminderSubscription,
    User,
    UserProfile,
)
from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.repositories import chat_repository
from app.services import archive_digest_service, email_recommend, profile_service
from app.services.subscription_service import next_occurrence

TZ = ZoneInfo("Asia/Shanghai")
DEFAULT_LEADS = {
    "urgent": [4320, 1440, 120],
    "important": [1440, 60, 10],
    "normal": [10],
}
URGENT_KINDS = {"exam", "payment", "competition"}
IMPORTANT_KINDS = {"activity", "outdoor", "academic", "assignment"}
_HHMM = re.compile(r"^([01]\d|2[0-3]):([0-5]\d)$")


@dataclass(slots=True)
class ReminderSettings:
    """用户提醒偏好。"""

    enabled: bool = True
    morning: str = "08:00"
    evening: str = "21:00"
    leads: dict[str, list[int]] = field(
        default_factory=lambda: {key: list(value) for key, value in DEFAULT_LEADS.items()}
    )

    def to_dict(self) -> dict[str, object]:
        return {
            "enabled": self.enabled,
            "morning": self.morning,
            "evening": self.evening,
            "leads": self.leads,
        }


@dataclass(slots=True)
class ReminderDelivery:
    """一条待外部投递的通知。"""

    id: str
    type: str
    title: str
    body: str
    scheduled_at: datetime
    mp_openid: str | None
    deeplink: str | None


def _tz(user: User) -> ZoneInfo:
    try:
        return ZoneInfo(user.timezone or "Asia/Shanghai")
    except Exception:  # noqa: BLE001 - 非法时区回落
        return TZ


def _aware(value: datetime) -> datetime:
    if value.tzinfo is None:
        return value.replace(tzinfo=UTC)
    return value.astimezone(UTC)


def _combine(day: date, value: str, tz: ZoneInfo) -> datetime:
    hour, minute = (int(part) for part in value.split(":"))
    return datetime.combine(day, time(hour, minute), tzinfo=tz).astimezone(UTC)


def _clean_leads(raw: object) -> dict[str, list[int]]:
    result: dict[str, list[int]] = {}
    if not isinstance(raw, dict):
        return {key: list(value) for key, value in DEFAULT_LEADS.items()}
    for level in ("urgent", "important", "normal"):
        values = raw.get(level)
        if not isinstance(values, list):
            result[level] = list(DEFAULT_LEADS[level])
            continue
        cleaned = sorted(
            {
                int(value)
                for value in values
                if isinstance(value, (int, float)) and 0 < int(value) <= 30 * 24 * 60
            }
        )[:5]
        result[level] = cleaned or list(DEFAULT_LEADS[level])
    return result


def settings_from_profile(extras: dict[str, object] | None) -> ReminderSettings:
    raw = (extras or {}).get("reminders")
    data = raw if isinstance(raw, dict) else {}
    morning = str(data.get("morning") or "08:00")
    evening = str(data.get("evening") or "21:00")
    if not _HHMM.match(morning):
        morning = "08:00"
    if not _HHMM.match(evening):
        evening = "21:00"
    return ReminderSettings(
        enabled=bool(data.get("enabled", True)),
        morning=morning,
        evening=evening,
        leads=_clean_leads(data.get("leads")),
    )


async def get_settings(session: AsyncSession, user: User) -> ReminderSettings:
    profile = await session.get(UserProfile, user.id)
    return settings_from_profile(profile.extras if profile else None)


async def update_settings(
    session: AsyncSession,
    user: User,
    settings: ReminderSettings,
) -> ReminderSettings:
    profile = await profile_service.get_or_create(session, user)
    extras = dict(profile.extras or {})
    extras["reminders"] = settings.to_dict()
    profile.extras = extras
    await session.commit()
    return settings


def _importance_level(
    event: CalendarEvent,
    assessment: EmailAssessment | None,
) -> str:
    if assessment and assessment.importance == "important":
        return "important"
    if event.urgency in {"urgent", "today"}:
        return "urgent"
    if event.urgency == "this_week" or event.kind in IMPORTANT_KINDS:
        return "important"
    if event.kind in URGENT_KINDS:
        return "urgent"
    return "normal"


def _leads_for(
    event: CalendarEvent,
    assessment: EmailAssessment | None,
    settings: ReminderSettings,
) -> list[int]:
    if isinstance(event.reminders, list):
        values = sorted(
            {
                int(value)
                for value in event.reminders
                if isinstance(value, (int, float)) and 0 < int(value) <= 30 * 24 * 60
            }
        )[:5]
        if values:
            return values
    level = _importance_level(event, assessment)
    return settings.leads.get(level, DEFAULT_LEADS["normal"])


def _event_body(event: CalendarEvent, tz: ZoneInfo) -> str:
    start = _aware(event.start_at)
    when = start.astimezone(tz).strftime("%m-%d %H:%M")
    location = f" @{event.location}" if event.location else ""
    return f"{when} {event.title}{location}"


async def _ensure_event_reminders(
    session: AsyncSession,
    now: datetime,
) -> None:
    rows = (
        await session.execute(
            select(CalendarEvent, User, EmailAssessment)
            .join(User, User.id == CalendarEvent.user_id)
            .outerjoin(
                EmailAssessment,
                EmailAssessment.email_id == CalendarEvent.source_email_id,
            )
            .where(
                CalendarEvent.status.in_(("active", "suggested", "confirmed")),
                CalendarEvent.start_at >= now,
                CalendarEvent.start_at <= now + timedelta(days=7),
            )
        )
    ).all()
    if not rows:
        return

    event_ids = [event.id for event, _, _ in rows]
    existing_rows = (
        await session.execute(
            select(Notification.calendar_event_id, Notification.scheduled_at).where(
                Notification.type == "event_reminder",
                Notification.calendar_event_id.in_(event_ids),
            )
        )
    ).all()
    existing = {
        (event_id, scheduled)
        for event_id, scheduled in existing_rows
        if event_id and scheduled
    }
    sub_rows = list(
        await session.scalars(
            select(ReminderSubscription).where(
                ReminderSubscription.calendar_event_id.in_(event_ids),
            )
        )
    )
    event_subs = {
        sub.calendar_event_id: sub for sub in sub_rows if sub.calendar_event_id
    }

    settings_cache: dict[str, ReminderSettings] = {}
    for event, user, assessment in rows:
        if user.id not in settings_cache:
            settings_cache[user.id] = await get_settings(session, user)
        settings = settings_cache[user.id]
        if not settings.enabled:
            continue
        tz = _tz(user)
        start = _aware(event.start_at)
        sub = event_subs.get(event.id)
        if sub is not None and not sub.enabled:
            continue
        leads = (
            [max(0, int(sub.lead_minutes))]
            if sub is not None
            else _leads_for(event, assessment, settings)
        )
        for lead in leads:
            scheduled = start - timedelta(minutes=lead)
            if scheduled < now - timedelta(minutes=10):
                continue
            key = (event.id, scheduled)
            if key in existing:
                continue
            session.add(
                Notification(
                    user_id=user.id,
                    type="event_reminder",
                    title=f"日程提醒：{event.title}",
                    body=_event_body(event, tz),
                    deeplink="pages/schedule/index",
                    calendar_event_id=event.id,
                    scheduled_at=scheduled,
                    status="scheduled",
                )
            )
            existing.add(key)


async def _ensure_digests(session: AsyncSession, now: datetime) -> None:
    horizon = now + timedelta(days=2)
    rows = (
        await session.execute(
            select(CalendarEvent, User)
            .join(User, User.id == CalendarEvent.user_id)
            .where(
                CalendarEvent.status.in_(("active", "suggested", "confirmed")),
                CalendarEvent.start_at >= now,
                CalendarEvent.start_at <= horizon,
            )
            .order_by(CalendarEvent.start_at.asc())
        )
    ).all()
    if not rows:
        return

    by_user: dict[str, tuple[User, list[CalendarEvent]]] = {}
    for event, user in rows:
        by_user.setdefault(user.id, (user, []))[1].append(event)

    for user, events in by_user.values():
        settings = await get_settings(session, user)
        if not settings.enabled:
            continue
        tz = _tz(user)
        local_now = now.astimezone(tz)
        today = local_now.date()
        tomorrow = today + timedelta(days=1)
        candidates = (
            ("morning_digest", "今日日程", today, settings.morning, today),
            ("evening_digest", "明日日程", tomorrow, settings.evening, tomorrow),
        )
        for kind, title, target_day, hhmm, event_day in candidates:
            target = _combine(target_day, hhmm, tz)
            if not (now < target <= now + timedelta(hours=24)):
                continue
            day_events = [
                event
                for event in events
                if _aware(event.start_at).astimezone(tz).date() == event_day
            ]
            if not day_events:
                continue
            exists = await session.scalar(
                select(Notification.id).where(
                    Notification.user_id == user.id,
                    Notification.type == kind,
                    Notification.scheduled_at == target,
                )
            )
            if exists is not None:
                continue
            lines = [_event_body(event, tz) for event in day_events[:5]]
            more = f"\n…还有 {len(day_events) - 5} 条" if len(day_events) > 5 else ""
            session.add(
                Notification(
                    user_id=user.id,
                    type=kind,
                    title=title,
                    body="\n".join(lines) + more,
                    deeplink="pages/schedule/index",
                    scheduled_at=target,
                    status="scheduled",
                )
            )


async def clear_for_event(session: AsyncSession, event_id: str) -> None:
    """日程变更/完成时清掉还没发的提醒，避免旧时间继续推送。"""
    await session.execute(
        delete(Notification).where(
            Notification.calendar_event_id == event_id,
            Notification.status == "scheduled",
        )
    )


async def _ensure_recurring(session: AsyncSession, now: datetime) -> None:
    subs = list(
        await session.scalars(
            select(ReminderSubscription).where(
                ReminderSubscription.kind == "recurring",
                ReminderSubscription.enabled.is_(True),
            )
        )
    )
    if not subs:
        return

    users = {
        user.id: user
        for user in await session.scalars(
            select(User).where(User.id.in_({sub.user_id for sub in subs}))
        )
    }
    for sub in subs:
        user = users.get(sub.user_id)
        if user is None:
            continue
        tz = _tz(user)
        next_run = sub.next_run_at
        if next_run is None:
            sub.next_run_at = next_occurrence(sub, now, tz)
            continue
        lead = max(0, int(sub.lead_minutes or 0))
        scheduled = _aware(next_run) - timedelta(minutes=lead)
        if scheduled > now:
            continue
        display = _aware(next_run).astimezone(tz).strftime("%m-%d %H:%M")
        session.add(
            Notification(
                user_id=user.id,
                type="recurring_subscription",
                title=f"订阅提醒：{sub.title}",
                body=f"{display} {sub.title}",
                deeplink="pages/schedule/index",
                scheduled_at=scheduled,
                status="scheduled",
            )
        )
        sub.last_run_at = now
        sub.next_run_at = next_occurrence(sub, now, tz)


async def due(
    session: AsyncSession,
    *,
    limit: int = 20,
) -> list[ReminderDelivery]:
    """只返回已到期通知，不生成新提醒。"""
    now = datetime.now(UTC)
    rows = (
        await session.execute(
            select(Notification, User)
            .join(User, User.id == Notification.user_id)
            .where(
                Notification.status == "scheduled",
                Notification.scheduled_at.is_not(None),
                Notification.scheduled_at <= now,
                (Notification.next_attempt_at.is_(None))
                | (Notification.next_attempt_at <= now),
            )
            .order_by(Notification.scheduled_at.asc())
            .limit(limit)
        )
    ).all()
    return [
        ReminderDelivery(
            id=notification.id,
            type=notification.type,
            title=notification.title,
            body=notification.body,
            scheduled_at=notification.scheduled_at,
            mp_openid=user.wechat_mp_openid,
            deeplink=notification.deeplink,
        )
        for notification, user in rows
        if notification.scheduled_at is not None
    ]


EMAIL_PUSH_LOOKBACK = timedelta(hours=24)
EMAIL_RECOMMEND_LOOKBACK = timedelta(days=30)
PUSH_NOTIFICATION_TYPES = ("important_email", "recommend_email")


def _important_push_text(
    email: Email,
    assessment: EmailAssessment,
) -> tuple[str, str]:
    subject = email.subject or "（无主题）"
    summary = (assessment.summary or email.snippet or "").strip()
    if assessment.urgency in {"urgent", "today"}:
        reason = "时间很紧，建议现在就看。"
    else:
        reason = "这封邮件比较重要，错过可能影响课程、考试或缴费。"
    body = f"{subject}"
    if summary:
        body += "\n" + summary[:180]
    body += f"\n理由：{reason}"
    return f"⭐ 重要邮件｜{subject[:32]}", body[:600]


def _recommend_push_text(
    email: Email,
    assessment: EmailAssessment | None,
    reason: str,
) -> tuple[str, str]:
    subject = email.subject or "（无主题）"
    summary = (
        (assessment.summary if assessment else "") or email.snippet or ""
    ).strip()
    body = f"{subject}"
    if summary:
        body += "\n" + summary[:180]
    body += f"\n理由：{reason}"
    return f"✨ AI 推荐｜{subject[:32]}", body[:600]


async def _append_email_chat(
    session: AsyncSession,
    user: User,
    *,
    email: Email,
    content: str,
    now: datetime,
) -> None:
    latest = await chat_repository.get_latest_session(session, user.id)
    if latest is None:
        latest = await chat_repository.create_session(session, user.id, now)
    latest.last_active_at = now
    session.add(
        ChatMessage(
            session_id=latest.id,
            role="assistant",
            content=content.strip()[:1200],
            task="email_push",
            action="push",
            targets=[
                {
                    "type": "email",
                    "id": email.id,
                    "title": email.subject or "（无主题）",
                }
            ],
            created_at=now,
        )
    )


async def _notify_email(
    session: AsyncSession,
    user: User,
    email: Email,
    *,
    kind: str,
    title: str,
    body: str,
    now: datetime,
) -> bool:
    exists = await session.scalar(
        select(Notification.id).where(
            Notification.user_id == user.id,
            Notification.email_id == email.id,
            Notification.type.in_(PUSH_NOTIFICATION_TYPES),
        )
    )
    if exists is not None:
        return False
    session.add(
        Notification(
            user_id=user.id,
            type=kind,
            title=title,
            body=body,
            deeplink=f"pages/email-detail/index?id={email.id}",
            email_id=email.id,
            scheduled_at=now,
            status="scheduled",
            created_at=now,
        )
    )
    await _append_email_chat(
        session,
        user,
        email=email,
        content=f"📬 {title}\n{body}",
        now=now,
    )
    return True


async def _ensure_email_pushes(session: AsyncSession, now: datetime) -> None:
    """新研判出的重要/推荐邮件进入服务号队列，同时写入聊天助手。"""
    trigger_rows = (
        await session.execute(
            select(User)
            .join(Mailbox, Mailbox.user_id == User.id)
            .join(Email, Email.mailbox_id == Mailbox.id)
            .join(EmailAssessment, EmailAssessment.email_id == Email.id)
            .where(
                Email.status.in_(("pending", "received")),
                Email.activity == "active",
                Email.not_interested.is_(False),
                Email.is_read_in_provider.is_(False),
                Email.received_at >= now - EMAIL_PUSH_LOOKBACK,
                EmailAssessment.assessed_at >= now - EMAIL_PUSH_LOOKBACK,
            )
            .distinct()
        )
    ).scalars().all()
    for user in trigger_rows:
        settings = await get_settings(session, user)
        if not settings.enabled:
            continue
        snapshot = await profile_service.summary_for_prompt(session, user)
        signals = email_recommend.ProfileSignals.from_snapshot(snapshot)
        aliases = await email_recommend.load_topic_aliases(session)

        rows = (
            await session.execute(
                select(Email, EmailAssessment)
                .join(Mailbox, Mailbox.id == Email.mailbox_id)
                .outerjoin(EmailAssessment, EmailAssessment.email_id == Email.id)
                .where(
                    Mailbox.user_id == user.id,
                    Email.status.in_(("pending", "received")),
                    Email.activity == "active",
                    Email.not_interested.is_(False),
                    Email.is_read_in_provider.is_(False),
                    Email.received_at >= now - EMAIL_RECOMMEND_LOOKBACK,
                )
                .order_by(Email.received_at.desc())
            )
        ).all()

        important: list[tuple[Email, EmailAssessment]] = []
        scored: list[object] = []
        for email, assessment in rows:
            if assessment is None:
                continue
            assessed_at = _aware(assessment.assessed_at)
            recent = (
                _aware(email.received_at) >= now - EMAIL_PUSH_LOOKBACK
                or assessed_at >= now - EMAIL_PUSH_LOOKBACK
            )
            if not recent:
                continue
            if email_recommend.is_critical(email, assessment):
                important.append((email, assessment))
                continue
            item = email_recommend.score_email(
                email, assessment, signals, now, aliases=aliases
            )
            if item is not None and item.band != "reject":
                scored.append(item)
        scored.sort(
            key=lambda item: (item.score, item.email.received_at),
            reverse=True,
        )

        changed = False
        for email, assessment in important:
            title, body = _important_push_text(email, assessment)
            if await _notify_email(
                session,
                user,
                email,
                kind="important_email",
                title=title,
                body=body,
                now=now,
            ):
                changed = True
        for item in scored[:3]:
            reason = item.reason_text or email_recommend.recommendation_reason(
                item, signals, now
            )
            title, body = _recommend_push_text(
                item.email, item.assessment, reason
            )
            if await _notify_email(
                session,
                user,
                item.email,
                kind="recommend_email",
                title=title,
                body=body,
                now=now,
            ):
                changed = True
        if changed:
            await session.commit()


async def _ensure_archive_digests(session: AsyncSession, now: datetime) -> None:
    """每天 12:00 / 20:00 为有新归档的用户生成一次归档简报。"""
    users = list(
        await session.scalars(
            select(User)
            .join(Mailbox, Mailbox.user_id == User.id)
            .join(Email, Email.mailbox_id == Mailbox.id)
            .where(
                Email.status == "archived",
                Email.archived_at.is_not(None),
                Email.archive_digested_at.is_(None),
            )
            .distinct()
        )
    )
    for user in users:
        settings = await get_settings(session, user)
        if not settings.enabled:
            continue
        slot = archive_digest_service.latest_slot(now, _tz(user))
        if slot is None:
            continue
        try:
            await archive_digest_service.generate_for_user(
                session,
                user,
                slot=slot,
                now=now,
            )
        except Exception:  # noqa: BLE001 - 单个用户失败不阻断其余用户
            await session.rollback()
            continue


async def tick(
    session: AsyncSession,
    *,
    limit: int = 20,
) -> list[ReminderDelivery]:
    """后端定时器：生成近期提醒/早晚报/周期订阅，返回到期通知。"""
    now = datetime.now(UTC)
    await _ensure_event_reminders(session, now)
    await _ensure_digests(session, now)
    await session.commit()
    await _ensure_archive_digests(session, now)
    await _ensure_email_pushes(session, now)
    await _ensure_recurring(session, now)
    await session.commit()
    return await due(session, limit=limit)


def _retry_delay_minutes(retry_count: int) -> int:
    """额度不足时的退避：5 分钟起步，最长 6 小时。"""
    return (5, 15, 30, 60, 180, 360)[min(max(retry_count, 0), 5)]


async def ack(
    session: AsyncSession,
    notification_id: str,
    *,
    status: str,
    reason: str | None = None,
) -> None:
    notification = await session.get(Notification, notification_id)
    if notification is None:
        return
    now = datetime.now(UTC)
    if status == "deferred":
        notification.status = "scheduled"
        notification.retry_count = int(notification.retry_count or 0) + 1
        notification.next_attempt_at = now + timedelta(
            minutes=_retry_delay_minutes(notification.retry_count - 1)
        )
        notification.last_error = (reason or "deferred")[:300]
        notification.suppress_reason = (reason or "deferred")[:100]
        await session.commit()
        return
    notification.status = status
    notification.suppress_reason = reason
    notification.last_error = (reason or "")[:300] or None
    notification.next_attempt_at = None
    if status == "sent":
        notification.sent_at = now
    await session.commit()


async def list_for_user(
    session: AsyncSession,
    user: User,
    *,
    limit: int = 30,
) -> list[Notification]:
    return list(
        await session.scalars(
            select(Notification)
            .where(Notification.user_id == user.id)
            .order_by(Notification.created_at.desc())
            .limit(limit)
        )
    )
