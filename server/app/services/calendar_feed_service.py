"""日历订阅源：保存日程快照并生成 ICS。"""

from __future__ import annotations

import secrets
from datetime import UTC, datetime
from zoneinfo import ZoneInfo

from shared.db.models import CalendarEvent, CalendarFeed, User
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.schemas.calendar_feed import CalendarFeedRequest

CST = ZoneInfo("Asia/Shanghai")

KIND_LABELS = {
    "exam": "考试",
    "payment": "缴费",
    "academic": "学籍",
    "assignment": "作业",
    "competition": "比赛",
    "activity": "活动",
    "outdoor": "户外",
    "notice": "通知",
}
KIND_COLORS = {
    "exam": "#B3261E",
    "payment": "#A23B1A",
    "academic": "#7A1F1F",
    "assignment": "#D0483F",
    "competition": "#C2410C",
    "activity": "#2E7D32",
    "outdoor": "#2E7D32",
    "notice": "#2F6FED",
}


def _escape(value: str) -> str:
    """转义 ICS 文本字段。"""
    return (
        value.replace("\\", "\\\\")
        .replace(";", "\\;")
        .replace(",", "\\,")
        .replace("\n", "\\n")
    )


def _ics_time(timestamp: int) -> str:
    """秒级时间戳转 ICS UTC 时间。"""
    date = datetime.fromtimestamp(timestamp, tz=UTC)
    return date.strftime("%Y%m%dT%H%M%SZ")


def _alarm_minutes(event: dict[str, object]) -> list[int]:
    """从日程中取出提醒分钟数列表；兼容旧的单值字段。"""
    raw = event.get("alarms")
    values: list[int] = []
    if isinstance(raw, list):
        for item in raw:
            try:
                minutes = int(item)
            except (TypeError, ValueError):
                continue
            if 0 < minutes <= 10080:
                values.append(minutes)
    if not values:
        try:
            single = int(event.get("alarm_minutes") or 0)
        except (TypeError, ValueError):
            single = 0
        if 0 < single <= 1440:
            values.append(single)
    return sorted(set(values), reverse=True)


def build_ics(events: list[dict[str, object]]) -> str:
    """把日程快照转换为 ICS 文本，按每条日程的提醒列表生成闹钟。"""
    stamp = _ics_time(int(datetime.now(UTC).timestamp()))
    lines = [
        "BEGIN:VCALENDAR",
        "VERSION:2.0",
        "PRODID:-//MailKit//Schedules//CN",
        "CALSCALE:GREGORIAN",
        "METHOD:PUBLISH",
        "X-WR-CALNAME:MailKit 日程",
    ]
    for event in events:
        try:
            start = int(event.get("start") or 0)
            end = int(event.get("end") or 0)
        except (TypeError, ValueError):
            continue
        if start <= 0 or end <= start:
            continue
        uid = _escape(str(event.get("uid") or f"mailcue-{start}"))
        title = _escape(str(event.get("title") or "日程"))
        description = _escape(str(event.get("description") or ""))
        location = _escape(str(event.get("location") or ""))
        kind = str(event.get("kind") or "notice")
        lines.extend(
            [
                "BEGIN:VEVENT",
                f"UID:{uid}@mailcue.ai",
                f"DTSTAMP:{stamp}",
                f"DTSTART:{_ics_time(start)}",
                f"DTEND:{_ics_time(end)}",
                f"SUMMARY:{title}",
                f"DESCRIPTION:{description}",
                f"CATEGORIES:{KIND_LABELS.get(kind, '通知')}",
                f"COLOR:{KIND_COLORS.get(kind, KIND_COLORS['notice'])}",
            ]
        )
        if location:
            lines.append(f"LOCATION:{location}")
        for minutes in _alarm_minutes(event):
            lines.extend(
                [
                    "BEGIN:VALARM",
                    f"TRIGGER:-PT{minutes}M",
                    "ACTION:DISPLAY",
                    f"DESCRIPTION:{title}",
                    "END:VALARM",
                ]
            )
        lines.append("END:VEVENT")
    lines.append("END:VCALENDAR")
    return "\r\n".join(lines) + "\r\n"


def _to_timestamp(value: datetime) -> int:
    """把数据库时间转为秒级时间戳；无时区值按 UTC 处理。"""
    if value.tzinfo is None:
        value = value.replace(tzinfo=UTC)
    return int(value.timestamp())


def _ics_date(value: datetime) -> str:
    """转成东八区日期（ICS 全天事件使用 VALUE=DATE）。"""
    if value.tzinfo is None:
        value = value.replace(tzinfo=UTC)
    return value.astimezone(CST).strftime("%Y%m%d")


def _event_alarm_minutes(event: CalendarEvent) -> list[int]:
    """读取日程的提醒分钟数；未设置时默认提前 10 分钟。"""
    values: list[int] = []
    for item in event.reminders or []:
        try:
            minutes = int(item)
        except (TypeError, ValueError):
            continue
        if 0 < minutes <= 10080:
            values.append(minutes)
    return sorted(set(values), reverse=True) or [10]


def build_event_ics(event: CalendarEvent) -> str:
    """把单条日程生成独立的 ICS 资源，供 CalDAV 写入。

    Args:
        event: 数据库中的日程。

    Returns:
        可直接 PUT 到 CalDAV 集合的 VCALENDAR 文本。
    """
    stamp = _ics_time(int(datetime.now(UTC).timestamp()))
    title = _escape(event.title or "日程")
    description = _escape(event.notes or "由 MailKit 同步")
    lines = [
        "BEGIN:VCALENDAR",
        "VERSION:2.0",
        "PRODID:-//MailKit//Schedules//CN",
        "CALSCALE:GREGORIAN",
        "METHOD:PUBLISH",
        "BEGIN:VEVENT",
        f"UID:{event.id}@mailcue.ai",
        f"DTSTAMP:{stamp}",
    ]
    if event.all_day:
        lines.extend(
            [
                f"DTSTART;VALUE=DATE:{_ics_date(event.start_at)}",
                f"DTEND;VALUE=DATE:{_ics_date(event.end_at)}",
            ]
        )
    else:
        lines.extend(
            [
                f"DTSTART:{_ics_time(_to_timestamp(event.start_at))}",
                f"DTEND:{_ics_time(_to_timestamp(event.end_at))}",
            ]
        )
    kind = event.kind or "notice"
    lines.extend(
        [
            f"SUMMARY:{title}",
            f"DESCRIPTION:{description}",
            f"CATEGORIES:{KIND_LABELS.get(kind, '通知')}",
            f"COLOR:{KIND_COLORS.get(kind, KIND_COLORS['notice'])}",
        ]
    )
    if event.location:
        lines.append(f"LOCATION:{_escape(event.location)}")
    for minutes in _event_alarm_minutes(event):
        lines.extend(
            [
                "BEGIN:VALARM",
                f"TRIGGER:-PT{minutes}M",
                "ACTION:DISPLAY",
                f"DESCRIPTION:{title}",
                "END:VALARM",
            ]
        )
    lines.extend(["END:VEVENT", "END:VCALENDAR"])
    return "\r\n".join(lines) + "\r\n"


async def upsert_feed(
    session: AsyncSession,
    user: User,
    payload: CalendarFeedRequest,
) -> CalendarFeed:
    """保存用户的日程快照，返回订阅源（含稳定 token）。"""
    feed = await session.scalar(
        select(CalendarFeed).where(CalendarFeed.user_id == user.id)
    )
    events = [event.model_dump() for event in payload.events]
    if feed is None:
        feed = CalendarFeed(
            user_id=user.id,
            token=secrets.token_hex(24),
            payload=events,
        )
        session.add(feed)
    else:
        feed.payload = events
    await session.commit()
    await session.refresh(feed)
    return feed


async def get_feed_by_token(
    session: AsyncSession,
    token: str,
) -> CalendarFeed | None:
    """按订阅 token 查询日历源。"""
    return await session.scalar(
        select(CalendarFeed).where(CalendarFeed.token == token)
    )
