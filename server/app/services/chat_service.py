"""聊天助手：自然语言 → 意图 → 确定性 CRUD。

LLM 只负责「文本 → 意图 JSON」的解析，不直接执行任何操作；
执行器是白名单化的确定性函数（复用 email_service / schedule_service），
破坏性操作（删除日程）先返回影响对象列表，用户二次确认后才执行。
LLM 不可用时降级为关键词规则解析。
"""

from __future__ import annotations

import json
import logging
import re
from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo

from shared.db.models import CalendarEvent, Email, Mailbox, User
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.schemas.chat import ChatCommandResponse, ChatTarget
from app.schemas.schedule import ScheduleCreate
from app.services import email_service, schedule_parser, schedule_service

logger = logging.getLogger(__name__)

DEFAULT_TIMEZONE = ZoneInfo("Asia/Shanghai")
MAX_MATCH = 20

#: 邮件快捷操作意图 → (动作, 文案)。
EMAIL_ACTIONS = {
    "archive_email": ("archive", "归档"),
    "todo_email": ("todo", "加入待办"),
    "snooze_email": ("snooze", "设为不提醒"),
}

INSTRUCTION = (
    "你是邮件助手意图解析器。把用户的中文指令解析成 JSON，只输出一个 JSON 对象，"
    "不要 markdown，不要解释。字段：intent 取值 archive_email / todo_email / "
    "snooze_email / create_schedule / delete_schedule / unknown；keyword 是用于"
    "匹配邮件主题或发件人、或匹配日程标题的关键词；create_schedule 时给出 "
    "schedule_title（日程标题）与 schedule_start（开始时间，ISO8601，无时区按"
    "用户当前时区；用户消息里会给出当前时间）；delete_schedule 时 keyword 匹配日程标题。"
    "识别规则：归档/archive→archive_email；待办/标重要/todo→todo_email；不提醒/稍后/snooze→snooze_email；"
    "提醒我/新建日程/加日程→create_schedule；删除日程/取消日程→delete_schedule；"
    "无法识别→unknown。"
)
_CODE_FENCE = re.compile(r"^```(?:json)?\s*|\s*```$", re.IGNORECASE)


async def _parse_intent(
    text: str,
    *,
    current: datetime | None = None,
    tz: ZoneInfo | timezone = DEFAULT_TIMEZONE,
) -> dict[str, object]:
    """LLM 解析意图；失败或不可用时降级为规则解析。"""
    now = current.astimezone(tz) if current else datetime.now(tz)
    try:
        raw = await schedule_parser._default_chat(
            settings,
            [
                {"role": "system", "content": INSTRUCTION},
                {
                    "role": "user",
                    "content": (
                        f"当前时间：{now:%Y-%m-%d %H:%M}（UTC{now:%z}）\n"
                        f"用户指令：{text}"
                    ),
                },
            ],
        )
        cleaned = _CODE_FENCE.sub("", raw.strip())
        data = json.loads(cleaned)
        if isinstance(data, dict) and data.get("intent"):
            return data
    except Exception:  # noqa: BLE001 - 解析失败走规则兜底
        logger.info("chat_intent_llm_fallback", extra={"len": len(text)})
    return _rule_parse(text)


def _rule_parse(text: str) -> dict[str, object]:
    """关键词规则兜底：识别高频指令，时间解析交给前端或 LLM。"""
    t = text.strip()
    lowered = t.lower()
    for marker, intent in (
        (("归档", "archive"), "archive_email"),
        (("待办", "标重要", "标为重要", "todo"), "todo_email"),
        (("不提醒", "稍后", "snooze"), "snooze_email"),
    ):
        for word in marker:
            if word in t or (word in lowered and word.isascii()):
                return {"intent": intent, "keyword": _strip_marker(t, marker)}
    for word in ("删除日程", "取消日程", "删掉日程"):
        if word in t:
            return {"intent": "delete_schedule", "keyword": _strip_marker(t, (word,))}
    for word in ("提醒我", "新建日程", "加日程", "提醒"):
        if word in t:
            return {
                "intent": "create_schedule",
                "schedule_title": _strip_marker(t, ("提醒我", "新建日程", "加日程", "提醒")),
                "schedule_start": None,
            }
    return {"intent": "unknown", "keyword": ""}


def _strip_marker(text: str, markers: tuple[str, ...]) -> str:
    for marker in markers:
        if marker in text:
            text = text.replace(marker, "", 1)
    return text.strip(" ：:，,。")


async def _match_emails(
    session: AsyncSession, user: User, keyword: str
) -> list[Email]:
    pattern = f"%{keyword}%"
    statement = (
        select(Email)
        .join(Mailbox, Mailbox.id == Email.mailbox_id)
        .where(
            Mailbox.user_id == user.id,
            Email.subject.ilike(pattern)
            | Email.sender_name.ilike(pattern)
            | Email.sender_address.ilike(pattern),
        )
        .order_by(Email.received_at.desc())
        .limit(MAX_MATCH)
    )
    return list(await session.scalars(statement))


async def _match_schedules(
    session: AsyncSession, user: User, keyword: str
) -> list[CalendarEvent]:
    statement = (
        select(CalendarEvent)
        .where(
            CalendarEvent.user_id == user.id,
            CalendarEvent.title.ilike(f"%{keyword}%"),
        )
        .order_by(CalendarEvent.start_at.asc())
        .limit(MAX_MATCH)
    )
    return list(await session.scalars(statement))


def _schedule_start(
    value: object, tz: ZoneInfo | timezone = DEFAULT_TIMEZONE
) -> datetime | None:
    """把意图里的开始时间解析为带客户端时区的 datetime。"""
    if not isinstance(value, str) or not value:
        return None
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return None
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=tz)
    return parsed


def _client_time(
    client_now: str | None, timezone_offset_minutes: int | None
) -> tuple[datetime | None, ZoneInfo | timezone]:
    """把客户端当前时间与偏移转成本地 datetime 和固定时区。"""
    offset = timezone_offset_minutes
    tz: ZoneInfo | timezone = DEFAULT_TIMEZONE
    if isinstance(offset, int) and -840 <= offset <= 840:
        tz = timezone(timedelta(minutes=-offset))
    if not client_now:
        return None, tz
    try:
        parsed = datetime.fromisoformat(client_now.replace("Z", "+00:00"))
    except ValueError:
        return None, tz
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=tz)
    return parsed.astimezone(tz), tz


async def run_command(
    session: AsyncSession,
    user: User,
    text: str,
    *,
    confirm: bool,
    parsed: dict[str, object] | None = None,
    client_now: str | None = None,
    timezone_offset_minutes: int | None = None,
) -> ChatCommandResponse:
    """解析并执行一条自然语言指令；编排器可透传已解析结果避免二次调用。"""
    current, tz = _client_time(client_now, timezone_offset_minutes)
    parsed = parsed or await _parse_intent(text, current=current, tz=tz)
    intent = str(parsed.get("intent") or "unknown")
    keyword = (parsed.get("keyword") or "").strip()

    if intent == "unknown":
        return ChatCommandResponse(
            intent=intent,
            message=(
                "我没听懂。试试：\n"
                "· 归档「奖学金」\n"
                "· 待办「选课」\n"
                "· 提醒我 明天下午3点 开会\n"
                "· 删除日程「组会」"
            ),
        )

    if intent in EMAIL_ACTIONS:
        action, label = EMAIL_ACTIONS[intent]
        emails = await _match_emails(session, user, keyword) if keyword else []
        if not emails:
            return ChatCommandResponse(
                intent=intent, message=f"没找到匹配「{keyword}」的邮件"
            )
        for email in emails:
            await email_service.apply_action(session, user, email.id, action)
        targets = [
            ChatTarget(type="email", id=email.id, title=email.subject)
            for email in emails
        ]
        return ChatCommandResponse(
            intent=intent,
            message=f"已{label} {len(emails)} 封邮件",
            targets=targets,
            affected=len(emails),
        )

    if intent == "create_schedule":
        title = (parsed.get("schedule_title") or keyword or "").strip()
        start = _schedule_start(parsed.get("schedule_start"), tz)
        if not title or start is None:
            return ChatCommandResponse(
                intent=intent,
                message="没识别到日程标题或时间。试试「提醒我 明天下午3点 开会」。",
            )
        all_day = parsed.get("schedule_all_day") is True
        end = start + (timedelta(days=1) if all_day else timedelta(minutes=30))
        events = await schedule_service.create_schedules(
            session,
            user,
            [
                ScheduleCreate(
                    title=title[:200],
                    start=int(start.timestamp()),
                    end=int(end.timestamp()),
                    all_day=all_day,
                    urgency="week",
                    source="manual",
                )
            ],
        )
        return ChatCommandResponse(
            intent=intent,
            message=f"已新建日程「{events[0].title}」",
            targets=[
                ChatTarget(type="schedule", id=events[0].id, title=events[0].title)
            ],
            affected=1,
        )

    if intent == "delete_schedule":
        schedules = await _match_schedules(session, user, keyword) if keyword else []
        if not schedules:
            return ChatCommandResponse(
                intent=intent, message=f"没找到匹配「{keyword}」的日程"
            )
        targets = [
            ChatTarget(type="schedule", id=item.id, title=item.title)
            for item in schedules
        ]
        if not confirm:
            return ChatCommandResponse(
                intent=intent,
                message=f"将删除 {len(schedules)} 条日程，请确认",
                needs_confirmation=True,
                targets=targets,
            )
        for item in schedules:
            await schedule_service.delete_schedule(session, user, item.id)
        return ChatCommandResponse(
            intent=intent,
            message=f"已删除 {len(schedules)} 条日程",
            targets=targets,
            affected=len(schedules),
        )

    return ChatCommandResponse(intent=intent, message="暂不支持该操作")
