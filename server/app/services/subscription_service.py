"""单次日程订阅与周期订阅。"""

from __future__ import annotations

from datetime import UTC, datetime, time, timedelta
from zoneinfo import ZoneInfo

from shared.db.models import CalendarEvent, ReminderSubscription, User
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.errors import NotFoundError
from app.schemas.subscription import SubscriptionCreate, SubscriptionUpdate

TZ = ZoneInfo("Asia/Shanghai")


def _tz(user: User) -> ZoneInfo:
    try:
        return ZoneInfo(user.timezone or "Asia/Shanghai")
    except Exception:  # noqa: BLE001
        return TZ


def _clock(value: str) -> time:
    hour, minute = (int(part) for part in value.split(":"))
    return time(hour, minute)


def next_occurrence(sub: ReminderSubscription, after: datetime, tz: ZoneInfo) -> datetime:
    """计算周期订阅的下一次触发时间。"""
    local = after.astimezone(tz)
    clock = _clock(sub.time_of_day or "09:00")
    if sub.rrule == "weekly":
        weekdays = set(sub.weekdays or [local.isoweekday()])
        for offset in range(0, 8):
            day = local.date() + timedelta(days=offset)
            candidate = datetime.combine(day, clock, tzinfo=tz)
            if day.isoweekday() in weekdays and candidate > local:
                return candidate.astimezone(UTC)
        next_week = local.date() + timedelta(days=7)
        return datetime.combine(next_week, clock, tzinfo=tz).astimezone(UTC)

    candidate = datetime.combine(local.date(), clock, tzinfo=tz)
    if candidate <= local:
        candidate += timedelta(days=1)
    return candidate.astimezone(UTC)


def _validate_weekdays(values: list[int] | None) -> list[int]:
    cleaned = sorted({int(v) for v in (values or []) if 1 <= int(v) <= 7})
    return cleaned or [1]


async def create(
    session: AsyncSession,
    user: User,
    payload: SubscriptionCreate,
) -> ReminderSubscription:
    """创建单次或周期订阅；单次日程按事件去重。"""
    if payload.kind == "event":
        event = await session.scalar(
            select(CalendarEvent).where(
                CalendarEvent.id == (payload.calendar_event_id or ""),
                CalendarEvent.user_id == user.id,
            )
        )
        if event is None:
            raise NotFoundError("日程不存在")
        existing = await session.scalar(
            select(ReminderSubscription).where(
                ReminderSubscription.user_id == user.id,
                ReminderSubscription.calendar_event_id == event.id,
            )
        )
        if existing is None:
            existing = ReminderSubscription(
                user_id=user.id,
                kind="event",
                title=payload.title or event.title,
                calendar_event_id=event.id,
                lead_minutes=payload.lead_minutes,
                enabled=payload.enabled,
            )
            session.add(existing)
        else:
            existing.title = payload.title or event.title
            existing.lead_minutes = payload.lead_minutes
            existing.enabled = payload.enabled
        # 旧提醒按旧规则生成过，清掉交给 scheduler 按新订阅重建。
        from app.services import reminder_service

        await reminder_service.clear_for_event(session, event.id)
        await session.commit()
        await session.refresh(existing)
        return existing

    sub = ReminderSubscription(
        user_id=user.id,
        kind="recurring",
        title=(payload.title or "周期提醒").strip()[:200],
        rrule=payload.rrule or "daily",
        weekdays=_validate_weekdays(payload.weekdays),
        time_of_day=payload.time_of_day or "09:00",
        lead_minutes=payload.lead_minutes,
        enabled=payload.enabled,
    )
    sub.next_run_at = next_occurrence(sub, datetime.now(UTC), _tz(user))
    session.add(sub)
    await session.commit()
    await session.refresh(sub)
    return sub


async def update(
    session: AsyncSession,
    user: User,
    subscription_id: str,
    payload: SubscriptionUpdate,
) -> ReminderSubscription:
    sub = await session.scalar(
        select(ReminderSubscription).where(
            ReminderSubscription.id == subscription_id,
            ReminderSubscription.user_id == user.id,
        )
    )
    if sub is None:
        raise NotFoundError("订阅不存在")
    if payload.enabled is not None:
        sub.enabled = payload.enabled
    if payload.lead_minutes is not None:
        sub.lead_minutes = payload.lead_minutes
    if sub.kind == "recurring":
        if payload.time_of_day is not None:
            sub.time_of_day = payload.time_of_day
        if payload.weekdays is not None:
            sub.weekdays = _validate_weekdays(payload.weekdays)
        sub.next_run_at = next_occurrence(sub, datetime.now(UTC), _tz(user))
    if sub.kind == "event" and sub.calendar_event_id:
        from app.services import reminder_service

        await reminder_service.clear_for_event(session, sub.calendar_event_id)
    await session.commit()
    await session.refresh(sub)
    return sub


async def delete(
    session: AsyncSession,
    user: User,
    subscription_id: str,
) -> None:
    sub = await session.scalar(
        select(ReminderSubscription).where(
            ReminderSubscription.id == subscription_id,
            ReminderSubscription.user_id == user.id,
        )
    )
    if sub is None:
        raise NotFoundError("订阅不存在")
    if sub.calendar_event_id:
        from app.services import reminder_service

        await reminder_service.clear_for_event(session, sub.calendar_event_id)
    await session.delete(sub)
    await session.commit()


async def list_for_user(
    session: AsyncSession,
    user: User,
) -> list[ReminderSubscription]:
    return list(
        await session.scalars(
            select(ReminderSubscription)
            .where(ReminderSubscription.user_id == user.id)
            .order_by(ReminderSubscription.created_at.desc())
        )
    )


def serialize(sub: ReminderSubscription) -> dict[str, object]:
    return {
        "id": sub.id,
        "kind": sub.kind,
        "title": sub.title,
        "calendar_event_id": sub.calendar_event_id,
        "rrule": sub.rrule,
        "weekdays": sub.weekdays,
        "time_of_day": sub.time_of_day,
        "lead_minutes": sub.lead_minutes,
        "enabled": sub.enabled,
        "next_run_at": sub.next_run_at,
        "last_run_at": sub.last_run_at,
    }
