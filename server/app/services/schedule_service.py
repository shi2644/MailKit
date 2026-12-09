"""日程服务：用户待办/日程的持久化与状态流转。

`calendar_events` 表同时服务于小程序日程页、日历订阅源和后续的
邮件自动生成日程，因此以服务端数据库为唯一数据源，小程序只做本地缓存。
"""

from __future__ import annotations

import asyncio
from datetime import UTC, datetime, timedelta

from shared.db.models import CalendarCaldavAccount, CalendarEvent, Email, User
from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.db import get_session_factory
from app.core.errors import DomainError, NotFoundError
from app.schemas.schedule import (
    ScheduleCreate,
    ScheduleResponse,
    ScheduleUpdate,
)
from app.services import caldav_service, reminder_service

DEFAULT_DURATION = timedelta(minutes=30)
STATUS_ACTIVE = "confirmed"
STATUS_DONE = "done"


async def _run_sync_task(user_id: str) -> None:
    """用独立会话后台同步 CalDAV，避免占用请求会话。"""
    factory = get_session_factory()
    async with factory() as session:
        user = await session.get(User, user_id)
        if user is not None:
            await caldav_service.sync_safely(session, user)


async def _schedule_sync(session: AsyncSession, user: User) -> None:
    """后台同步 CalDAV；仅在有账户时执行，不阻塞日程写操作。"""
    account = await session.scalar(
        select(CalendarCaldavAccount.id).where(
            CalendarCaldavAccount.user_id == user.id
        )
    )
    if account is not None:
        asyncio.create_task(_run_sync_task(user.id))


def _to_datetime(timestamp: int) -> datetime:
    """秒级时间戳转 UTC 时间。"""
    return datetime.fromtimestamp(timestamp, tz=UTC)


def _to_timestamp(value: datetime) -> int:
    """UTC 时间转秒级时间戳；SQLite 读出的无时区值按 UTC 处理。"""
    if value.tzinfo is None:
        value = value.replace(tzinfo=UTC)
    return int(value.timestamp())


def serialize(event: CalendarEvent) -> ScheduleResponse:
    """把 ORM 记录转换为接口响应。"""
    return ScheduleResponse(
        id=event.id,
        title=event.title,
        start=_to_timestamp(event.start_at),
        end=_to_timestamp(event.end_at),
        all_day=event.all_day,
        urgency=event.urgency,
        kind=event.kind,
        status=event.status,
        done=event.status == STATUS_DONE,
        source=event.source,
        source_email_id=event.source_email_id,
        location=event.location,
        notes=event.notes,
        reminders=event.reminders,
        created_at=event.created_at,
        completed_at=event.completed_at,
    )


async def get_schedule(
    session: AsyncSession,
    user: User,
    schedule_id: str,
) -> CalendarEvent:
    """读取当前用户的一条日程；不存在或不属于该用户时返回 404。"""
    event = await session.scalar(
        select(CalendarEvent).where(
            CalendarEvent.id == schedule_id,
            CalendarEvent.user_id == user.id,
        )
    )
    if event is None:
        raise NotFoundError("日程不存在")
    return event


async def list_schedules(
    session: AsyncSession,
    user: User,
    start: int | None = None,
    end: int | None = None,
) -> list[CalendarEvent]:
    """列出当前用户的日程，可按时间窗口过滤（含跨窗口边界的日程）。"""
    statement = select(CalendarEvent).where(CalendarEvent.user_id == user.id)
    if start is not None:
        statement = statement.where(CalendarEvent.end_at >= _to_datetime(start))
    if end is not None:
        statement = statement.where(CalendarEvent.start_at <= _to_datetime(end))
    statement = statement.order_by(
        CalendarEvent.start_at.asc(), CalendarEvent.created_at.asc()
    )
    return list(await session.scalars(statement))


async def create_schedules(
    session: AsyncSession,
    user: User,
    payloads: list[ScheduleCreate],
) -> list[CalendarEvent]:
    """批量创建日程；来源为手动时忽略邮件关联。"""
    events: list[CalendarEvent] = []
    for payload in payloads:
        start_at = _to_datetime(payload.start)
        if payload.end is not None:
            end_at = _to_datetime(payload.end)
        elif payload.all_day:
            # 全天日程默认占用当天 24 小时。
            end_at = start_at + timedelta(days=1)
        else:
            end_at = start_at + DEFAULT_DURATION
        if end_at <= start_at:
            raise DomainError("结束时间必须晚于开始时间")
        source = payload.source
        events.append(
            CalendarEvent(
                user_id=user.id,
                title=payload.title,
                start_at=start_at,
                end_at=end_at,
                all_day=payload.all_day,
                location=payload.location,
                notes=payload.notes,
                source=source,
                source_email_id=(
                    payload.source_email_id if source == "email" else None
                ),
                status=STATUS_ACTIVE,
                urgency=payload.urgency,
                kind=payload.kind,
                reminders=payload.reminders,
            )
        )
    session.add_all(events)
    await session.commit()
    for event in events:
        await session.refresh(event)
    # 已添加 CalDAV 账户的用户：把变更同步到手机系统日历。
    await _schedule_sync(session, user)
    return events


async def update_schedule(
    session: AsyncSession,
    user: User,
    schedule_id: str,
    payload: ScheduleUpdate,
) -> CalendarEvent:
    """更新日程字段或完成状态。

    只改开始时间时保持原有时长；任何导致结束时间不晚于开始时间的
    修改都会被拒绝。
    """
    event = await get_schedule(session, user, schedule_id)

    if payload.title is not None:
        event.title = payload.title
    if payload.urgency is not None:
        event.urgency = payload.urgency
    if payload.notes is not None:
        event.notes = payload.notes

    if payload.start is not None:
        duration = event.end_at - event.start_at
        event.start_at = _to_datetime(payload.start)
        if payload.end is None:
            event.end_at = event.start_at + duration
    if payload.end is not None:
        event.end_at = _to_datetime(payload.end)
    if event.end_at <= event.start_at:
        raise DomainError("结束时间必须晚于开始时间")

    # 时间或完成状态变化后，旧提醒作废，交给提醒 tick 重新生成。
    if (
        payload.start is not None
        or payload.end is not None
        or payload.done is not None
    ):
        await reminder_service.clear_for_event(session, event.id)

    if payload.done is not None:
        if payload.done:
            event.status = STATUS_DONE
            if event.completed_at is None:
                event.completed_at = datetime.now(UTC)
        else:
            event.status = STATUS_ACTIVE
            event.completed_at = None
        if event.source_email_id:
            email = await session.get(Email, event.source_email_id)
            if email is not None:
                email.status = "handled" if payload.done else "pending"

    await session.commit()
    await session.refresh(event)
    await _schedule_sync(session, user)
    return event


async def delete_schedule(
    session: AsyncSession,
    user: User,
    schedule_id: str,
) -> None:
    """删除一条日程。

    使用语句删除而不是 ORM delete，避免触发无关关系加载；
    关联的邮件动作/通知由数据库外键的 SET NULL 处理。
    """
    await get_schedule(session, user, schedule_id)
    await reminder_service.clear_for_event(session, schedule_id)
    event = await session.scalar(
        select(CalendarEvent).where(
            CalendarEvent.id == schedule_id,
            CalendarEvent.user_id == user.id,
        )
    )
    if event is not None and event.source_email_id:
        email = await session.get(Email, event.source_email_id)
        if email is not None and email.status == "handled":
            email.status = "pending"
    await session.execute(
        delete(CalendarEvent).where(
            CalendarEvent.id == schedule_id,
            CalendarEvent.user_id == user.id,
        )
    )
    await session.commit()
    await _schedule_sync(session, user)
