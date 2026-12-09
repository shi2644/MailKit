"""按邮件研判时间判断活动是否还来得及，并解析查询的时间范围。"""

from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

from shared.db.models import Email

TZ = ZoneInfo("Asia/Shanghai")
MIN_CONFIDENCE = 0.5
EVENT_TYPES = {"event", "exam"}
DEADLINE_TYPES = {"deadline", "payment", "reply"}
REGISTRATION_TYPE = "registration"

_ACTIVITY_NOUNS = (
    "活动",
    "音乐",
    "音乐会",
    "演唱会",
    "演奏会",
    "音乐节",
    "演出",
    "讲座",
    "比赛",
    "竞赛",
    "展览",
    "社团",
    "运动会",
    "电影",
)
_OPEN_MARKERS = (
    "来得及",
    "还没截止",
    "还没结束",
    "未截止",
    "还能报名",
    "还能参加",
    "可以报名",
    "开放报名",
    "报名中",
    "即将",
    "接下来",
    "有什么活动",
    "有哪些活动",
    "最近想",
    "想听",
    "想看",
    "想参加",
    "想去",
    "想玩",
)
_EXPIRED_MARKERS = ("错过", "已截止", "截止了", "过期", "已结束", "往期")
_NEGATIONS = ("还没", "没有", "未", "来得及")


@dataclass(frozen=True, slots=True)
class EmailTime:
    """研判 JSON 中一条可解析的时间。"""

    type: str
    start: datetime
    end: datetime
    raw: str
    confidence: float


@dataclass(frozen=True, slots=True)
class EmailTimeInfo:
    """一封邮件是否还有未来可行动的时间。"""

    has_time: bool
    status: str  # open / expired / unknown
    open_at: datetime | None
    last_at: datetime | None
    label: str


@dataclass(frozen=True, slots=True)
class TimeIntent:
    """用户一句话里的时间范围与“未截止”意图。"""

    mode: str = "any"  # any / open / expired
    start: datetime | None = None
    end: datetime | None = None
    label: str = ""


def _parse_clock(value: object) -> str | None:
    if isinstance(value, str) and re.fullmatch(r"\d{1,2}:\d{2}", value):
        return value
    return None


def _parse_time(
    date_value: object,
    clock_value: object,
    *,
    end_of_day: bool,
) -> datetime | None:
    if not isinstance(date_value, str) or not date_value:
        return None
    clock = _parse_clock(clock_value)
    text = f"{date_value}T{clock or ('23:59' if end_of_day else '00:00')}:00"
    try:
        return datetime.fromisoformat(text).replace(tzinfo=TZ)
    except ValueError:
        return None


def _time_items(email: Email) -> list[EmailTime]:
    """从 analysis_json 的 guess.times / events[].times 取时间。"""
    analysis = email.analysis_json
    if not isinstance(analysis, dict):
        return []
    guess = analysis.get("guess")
    if not isinstance(guess, dict):
        return []
    raw_items: list[object] = list(guess.get("times") or [])
    for event in guess.get("events") or []:
        if isinstance(event, dict):
            raw_items.extend(event.get("times") or [])

    items: list[EmailTime] = []
    for item in raw_items:
        if not isinstance(item, dict):
            continue
        try:
            confidence = float(item.get("confidence") or 0.0)
        except (TypeError, ValueError):
            confidence = 0.0
        if confidence < MIN_CONFIDENCE:
            continue
        start = _parse_time(
            item.get("start_date"),
            item.get("start_time"),
            end_of_day=not item.get("start_time"),
        )
        if start is None:
            continue
        end = _parse_time(
            item.get("end_date"),
            item.get("end_time"),
            end_of_day=not item.get("end_time"),
        )
        if item.get("kind") == "point" or end is None:
            end = start
        items.append(
            EmailTime(
                type=str(item.get("type") or "event"),
                start=start,
                end=end,
                raw=str(item.get("raw") or ""),
                confidence=confidence,
            )
        )
    return items


def _fmt(value: datetime | None) -> str:
    if value is None:
        return ""
    local = value.astimezone(TZ)
    if local.hour == 0 and local.minute == 0:
        return local.strftime("%m-%d")
    if local.hour == 23 and local.minute == 59:
        return local.strftime("%m-%d")
    return local.strftime("%m-%d %H:%M")


def _expired_label(items: list[EmailTime]) -> str:
    registrations = [item for item in items if item.type == REGISTRATION_TYPE]
    if registrations:
        latest = max(registrations, key=lambda item: item.end)
        return f"报名已截止 {_fmt(latest.end)}"
    events = [item for item in items if item.type in EVENT_TYPES]
    if events:
        latest = max(events, key=lambda item: item.end)
        return f"活动已结束 {_fmt(latest.end)}"
    latest = max(items, key=lambda item: item.end)
    return f"已截止 {_fmt(latest.end)}"


def time_info(email: Email, now: datetime | None = None) -> EmailTimeInfo:
    """判断邮件是仍可报名/参加、已结束，还是没读到时间。"""
    current = (now or datetime.now(TZ)).astimezone(TZ)
    items = _time_items(email)
    if not items:
        return EmailTimeInfo(
            has_time=False,
            status="unknown",
            open_at=None,
            last_at=None,
            label="时间待确认",
        )

    registrations = [item for item in items if item.type == REGISTRATION_TYPE]
    open_registrations = [item for item in registrations if item.end >= current]
    if open_registrations:
        target = min(open_registrations, key=lambda item: item.end)
        return EmailTimeInfo(
            has_time=True,
            status="open",
            open_at=target.end,
            last_at=max(item.end for item in items),
            label=f"报名截止 {_fmt(target.end)}",
        )
    if registrations:
        return EmailTimeInfo(
            has_time=True,
            status="expired",
            open_at=None,
            last_at=max(item.end for item in items),
            label=_expired_label(items),
        )

    events = [item for item in items if item.type in EVENT_TYPES]
    open_events = [item for item in events if item.end >= current]
    if open_events:
        target = min(open_events, key=lambda item: item.start)
        noun = "考试" if target.type == "exam" else "活动"
        if target.start >= current:
            label = f"{noun} {_fmt(target.start)}"
            open_at = target.start
        else:
            label = f"{noun}进行中，{_fmt(target.end)} 结束"
            open_at = target.end
        return EmailTimeInfo(
            has_time=True,
            status="open",
            open_at=open_at,
            last_at=max(item.end for item in items),
            label=label,
        )

    deadlines = [item for item in items if item.type in DEADLINE_TYPES]
    open_deadlines = [item for item in deadlines if item.end >= current]
    if open_deadlines:
        target = min(open_deadlines, key=lambda item: item.end)
        return EmailTimeInfo(
            has_time=True,
            status="open",
            open_at=target.end,
            last_at=max(item.end for item in items),
            label=f"截止 {_fmt(target.end)}",
        )

    future_others = [item for item in items if item.end >= current]
    if future_others:
        target = min(future_others, key=lambda item: item.start)
        return EmailTimeInfo(
            has_time=True,
            status="open",
            open_at=target.start,
            last_at=max(item.end for item in items),
            label=f"时间 {_fmt(target.start)}",
        )

    return EmailTimeInfo(
        has_time=True,
        status="expired",
        open_at=None,
        last_at=max(item.end for item in items),
        label=_expired_label(items),
    )


def format_hint(email: Email, now: datetime | None = None) -> str:
    info = time_info(email, now)
    return info.label if info.has_time else ""


def _next_week_start(now: datetime) -> datetime:
    today = now.replace(hour=0, minute=0, second=0, microsecond=0)
    return today + timedelta(days=7 - today.weekday())


def _weekend_window(now: datetime) -> tuple[datetime, datetime]:
    today = now.replace(hour=0, minute=0, second=0, microsecond=0)
    saturday = today + timedelta(days=(5 - today.weekday()) % 7)
    if saturday < today:
        saturday += timedelta(days=7)
    return max(now, saturday), saturday + timedelta(days=2)


def _window_days(text: str) -> int | None:
    match = re.search(r"(?:最近|近|未来|接下来)\s*(\d+)\s*天", text)
    if match:
        return max(1, min(int(match.group(1)), 180))
    return None


def looks_like_activity(text: str) -> bool:
    return any(word in text for word in _ACTIVITY_NOUNS)


def parse_time_intent(text: str, now: datetime) -> TimeIntent:
    """从“还来得及/已截止/这周末”等表达里取时间范围。"""
    current = now.astimezone(TZ)
    expired = any(word in text for word in _EXPIRED_MARKERS)
    negated = any(word in text for word in _NEGATIONS)
    if expired and not negated:
        days = _window_days(text) or 30
        if "上周" in text:
            start = _next_week_start(current) - timedelta(days=14)
            end = start + timedelta(days=7)
            label = "上周"
        elif "上个月" in text:
            first = current.replace(day=1)
            end = first
            start = (first - timedelta(days=1)).replace(day=1)
            label = "上个月"
        else:
            end = current
            start = current - timedelta(days=days)
            label = f"最近 {days} 天"
        return TimeIntent("expired", start, end, label)

    wants_open = any(word in text for word in _OPEN_MARKERS)
    if not wants_open:
        return TimeIntent()

    today = current.replace(hour=0, minute=0, second=0, microsecond=0)
    if "这周末" in text or "周末" in text:
        start, end = _weekend_window(current)
        return TimeIntent("open", start, end, "这周末")
    if "下周" in text:
        start = _next_week_start(current)
        return TimeIntent("open", start, start + timedelta(days=7), "下周")
    if "本周" in text or "这周" in text:
        return TimeIntent(
            "open",
            current,
            _next_week_start(current),
            "本周",
        )
    if "本月" in text or "这个月" in text:
        start = today.replace(day=1)
        end = (start + timedelta(days=32)).replace(day=1)
        return TimeIntent("open", current, end, "本月")
    days = _window_days(text) or 30
    return TimeIntent("open", current, current + timedelta(days=days), "近期")
