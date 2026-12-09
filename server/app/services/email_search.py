"""Agent 邮件检索：自然语言筛选 + AI 摘要检索 + 语义扩展。"""

from __future__ import annotations

import json
import logging
import re
from dataclasses import dataclass, field, replace
from datetime import UTC, datetime, timedelta
from zoneinfo import ZoneInfo

from shared.db.models import Email, EmailAssessment, Mailbox, User
from sqlalchemy import and_, func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.services import email_time_scope, schedule_parser

logger = logging.getLogger(__name__)
TZ = ZoneInfo("Asia/Shanghai")
MAX_RESULTS = 10
CANDIDATE_LIMIT = 80
ACTIVE_CANDIDATE_LIMIT = 300

_TIME_PATTERNS: tuple[tuple[re.Pattern[str], str], ...] = (
    (re.compile(r"今天|今日"), "today"),
    (re.compile(r"昨天|昨日"), "yesterday"),
    (re.compile(r"前天"), "before_yesterday"),
    (re.compile(r"本周|这周|这个星期"), "this_week"),
    (re.compile(r"上周|上个星期"), "last_week"),
    (re.compile(r"本月|这个月"), "this_month"),
    (re.compile(r"上个月|上月"), "last_month"),
    (re.compile(r"(\d+)\s*天前"), "days_ago"),
    (re.compile(r"最近\s*(\d+)\s*天|近\s*(\d+)\s*天"), "last_days"),
    (re.compile(r"最近一周|近一周|最近\s*7\s*天"), "last_week_days"),
    (re.compile(r"最近一个月|近一个月|最近\s*30\s*天"), "last_month_days"),
)

_FILTER_WORDS = (
    "帮我",
    "请",
    "找一下",
    "查一下",
    "搜索",
    "筛选",
    "看看",
    "查看",
    "我的",
    "邮件",
    "收件箱",
    "有没有",
    "哪些",
    "带附件",
    "有附件",
    "附件",
    "未读",
    "没读",
    "未查看",
    "重要",
    "紧急",
    "最新",
    "最近",
    "查找",
    "找",
    "再",
    "给我",
    "相关",
    "关于",
    "有的话",
    "立刻",
    "告诉我",
    "来自",
    "发的",
    "还来得及",
    "还没截止",
    "未截止",
    "还能报名",
    "还能参加",
    "可以报名",
    "开放报名",
    "已截止",
    "已结束",
    "过期",
    "往期",
    "错过",
    "想听",
    "想看",
    "想参加",
    "想去",
    "想玩",
    "这周末",
    "周末",
    "下周",
    "本周",
    "这周",
    "本月",
    "这个月",
    "近期",
    "新邮件",
    "新发来",
    "新收到",
    "刚收到",
    "新的邮件",
    "上午",
    "下午",
    "中午",
    "晚上",
    "早上",
    "凌晨",
    "全天",
    "整晚",
    "夜里",
)

_LLM_EXPAND_INSTRUCTION = (
    "你是邮件检索关键词扩展器。结合用户当前查询和对话上下文，"
    "扩展成 2-5 个中文关键词或同义词，优先使用上下文里出现过的事物。"
    "同一概念的不同说法、简称和常见写法都要列出，"
    "例如“失物招领”可以扩展为“失物认领、失物、遗失物品、寻物启事”。"
    "只输出 JSON：{\"keywords\":[\"...\"]}。不要解释，不要输出无关词。"
)


@dataclass(slots=True)
class EmailQuery:
    """一次邮件检索的结构化条件。"""

    keyword: str = ""
    sender: str = ""
    date_from: datetime | None = None
    date_to: datetime | None = None
    unread: bool = False
    attachments: bool = False
    no_attachments: bool = False
    important_only: bool = False
    urgent_only: bool = False
    sort: str = "recent"
    latest_only: bool = False
    labels: list[str] = field(default_factory=list)
    #: 只看还没截止/还没结束的邮件。
    active_only: bool = False
    #: 只看已经截止/结束的邮件。
    show_expired: bool = False
    #: 只看待处理/收件箱中的邮件。
    pending_only: bool = False
    #: 活动时间（不是收件时间）的筛选窗口。
    activity_from: datetime | None = None
    activity_to: datetime | None = None
    activity_label: str = ""
    now: datetime | None = None

    def describe(self) -> str:
        parts = list(self.labels)
        if self.activity_label:
            parts.append(self.activity_label)
        if self.keyword:
            parts.append(f"关键词「{self.keyword}」")
        if self.sender:
            parts.append(f"发件人「{self.sender}」")
        return "、".join(dict.fromkeys(parts))


@dataclass(frozen=True)
class EmailHit:
    """一条命中的邮件及研判。"""

    email: Email
    assessment: EmailAssessment | None


def _local_now(
    client_now: str | None,
    timezone_offset_minutes: int | None,
) -> datetime:
    """返回客户端本地时间；优先用客户端时间，避免“今天”被服务器时区带偏。"""
    tz: ZoneInfo | object = TZ
    if isinstance(timezone_offset_minutes, int) and -840 <= timezone_offset_minutes <= 840:
        from datetime import timezone as _timezone

        tz = _timezone(timedelta(minutes=-timezone_offset_minutes))
    now = datetime.now(tz)  # type: ignore[arg-type]
    if client_now:
        try:
            parsed = datetime.fromisoformat(client_now.replace("Z", "+00:00"))
        except ValueError:
            parsed = None
        if parsed is not None:
            if parsed.tzinfo is None:
                parsed = parsed.replace(tzinfo=tz)  # type: ignore[arg-type]
            now = parsed.astimezone(tz)  # type: ignore[arg-type]
    return now


def _day_start(value: datetime) -> datetime:
    return value.replace(hour=0, minute=0, second=0, microsecond=0)


def _utc(value: datetime) -> datetime:
    return value.astimezone(UTC)


def _time_range(name: str, match: re.Match[str], now: datetime) -> tuple[datetime, datetime]:
    """把时间短语换算成 [start, end) 的 UTC 区间。"""
    today = _day_start(now)
    if name == "today":
        start, end = today, today + timedelta(days=1)
    elif name == "yesterday":
        start, end = today - timedelta(days=1), today
    elif name == "before_yesterday":
        start, end = today - timedelta(days=2), today - timedelta(days=1)
    elif name == "this_week":
        start = today - timedelta(days=today.weekday())
        end = start + timedelta(days=7)
    elif name == "last_week":
        start = today - timedelta(days=today.weekday() + 7)
        end = start + timedelta(days=7)
    elif name == "this_month":
        start = today.replace(day=1)
        end = (start + timedelta(days=32)).replace(day=1)
    elif name == "last_month":
        end = today.replace(day=1)
        start = (end - timedelta(days=1)).replace(day=1)
    elif name == "days_ago":
        days = int(match.group(1))
        start = today - timedelta(days=days)
        end = start + timedelta(days=1)
    elif name == "last_days":
        days = int(match.group(1) or match.group(2) or 7)
        start, end = today - timedelta(days=days), today + timedelta(days=1)
    elif name == "last_week_days":
        start, end = today - timedelta(days=7), today + timedelta(days=1)
    else:  # last_month_days
        start, end = today - timedelta(days=30), today + timedelta(days=1)
    return _utc(start), _utc(end)


def _strip_filter_terms(value: str) -> str:
    result = re.sub(r"跟(.+?)相关", lambda match: f" {match.group(1)} ", value)
    for word in _FILTER_WORDS:
        result = result.replace(word, " ")
    for word in ("可以", "能不能", "能否", "麻烦", "留意一下", "留意", "一下"):
        result = result.replace(word, " ")
    result = re.sub(
        r"最近\s*\d+\s*天|近\s*\d+\s*天|最近一周|近一周|最近一个月|近一个月",
        " ",
        result,
    )
    result = re.sub(r"(来自|发件人[：:]?)\s*\S+", " ", result)
    result = re.sub(r"\S{1,20}发的", " ", result)
    result = re.sub(r"^(?:找|再|发|的|有|\s)+", "", result)
    result = re.sub(r"(?:^|\s)(?:找|再|发|的)(?=\s|$)", " ", result)
    result = re.sub(r"[吗呢]\s*[？?]?\s*$", "", result)
    result = re.sub(r"\s+", " ", result)
    return result.strip(" 的地得：:，,。.!?！？吗呢")


def parse_email_query(
    text: str,
    base_keyword: str,
    *,
    client_now: str | None = None,
    timezone_offset_minutes: int | None = None,
) -> EmailQuery:
    """从自然语言里抽取过滤条件；不调用模型，保证快且可测试。"""
    now = _local_now(client_now, timezone_offset_minutes)
    query = EmailQuery(now=now)
    remaining = base_keyword or text
    intent = email_time_scope.parse_time_intent(text, now)
    if intent.mode == "open":
        query.active_only = True
        query.activity_from = intent.start
        query.activity_to = intent.end
        query.activity_label = intent.label
    elif intent.mode == "expired":
        query.show_expired = True
        query.activity_from = intent.start
        query.activity_to = intent.end
        query.activity_label = intent.label

    for pattern, name in _TIME_PATTERNS:
        match = pattern.search(text)
        if match:
            if intent.mode == "any":
                query.date_from, query.date_to = _time_range(name, match, now)
            query.labels.append(match.group(0))
            remaining = pattern.sub(" ", remaining)
            break

    new_mail = (
        "最新" not in text
        and any(
            word in text
            for word in ("新邮件", "新发来", "新收到", "刚收到", "新的邮件")
        )
    )
    if new_mail:
        if query.date_from is None:
            query.date_from = _utc(now - timedelta(days=3))
        query.labels.append("最近新邮件")

    if any(word in text for word in ("未读", "没读", "未查看")):
        query.unread = True
        query.labels.append("未读")
        remaining = re.sub(r"未读|没读|未查看", " ", remaining)

    if any(word in text for word in ("没有附件", "无附件", "不带附件", "没附件")):
        query.no_attachments = True
        query.labels.append("无附件")
        remaining = re.sub(r"没有附件|无附件|不带附件|没附件", " ", remaining)
    elif any(word in text for word in ("附件", "带附件", "有附件")):
        query.attachments = True
        query.labels.append("有附件")
        remaining = re.sub(r"带附件|有附件|附件", " ", remaining)

    if "紧急" in text or "急" in text:
        query.urgent_only = True
        query.labels.append("紧急")
        remaining = re.sub(r"紧急|急", " ", remaining)
    elif "重要" in text:
        query.important_only = True
        query.labels.append("重要")
        remaining = re.sub(r"重要", " ", remaining)

    sender_match = (
        re.search(r"发件人[：:]?\s*([^\s，。的]{1,30})", text)
        or re.search(r"来自\s*([^\s，。的]{1,30})", text)
        or re.search(r"([^\s，。的]{1,20})发的", text)
    )
    if sender_match:
        sender = sender_match.group(1).strip()
        for word in (
            "再", "帮我", "找一下", "找", "查一下", "查",
            "搜索", "筛选", "看看", "查看", "我的",
        ):
            sender = sender.replace(word, "")
        sender = sender.strip(" 的：:，,。.!?！？")
        if sender:
            query.sender = sender
            query.labels.append(f"发件人 {query.sender}")
            remaining = re.sub(re.escape(sender_match.group(0)), " ", remaining)
            # 路由可能先把“的”去掉了，再单独移除发件人名字。
            remaining = remaining.replace(query.sender, " ")

    if "最旧" in text or "最早" in text:
        query.sort = "oldest"
    elif "最新" in text:
        query.latest_only = True
    elif query.important_only or query.urgent_only:
        query.sort = "important"

    keyword = _strip_filter_terms(remaining).strip()
    if new_mail and keyword in {"新", "有新", "新的"}:
        keyword = ""
    if keyword in {"发", "的"}:
        keyword = ""
    if keyword in {"最近", "最新", "邮件", "邮件里"}:
        keyword = ""
    query.keyword = keyword
    return query


def _keyword_conditions(keyword: str) -> list[object]:
    """同一关键词的多种写法是 OR，避免“失物招领 失物认领”要求同时命中。"""
    terms = [term for term in re.split(r"\s+", keyword.strip()) if term]
    conditions: list[object] = []
    for term in terms:
        pattern = f"%{term}%"
        conditions.append(
            or_(
                Email.subject.ilike(pattern),
                Email.sender_name.ilike(pattern),
                Email.sender_address.ilike(pattern),
                Email.snippet.ilike(pattern),
                EmailAssessment.summary.ilike(pattern),
                EmailAssessment.why_text.ilike(pattern),
            )
        )
    return [or_(*conditions)] if conditions else []


async def _expand_keywords(text: str, context_text: str = "") -> list[str]:
    """首轮没结果时让模型给同义词；失败静默。"""
    if not settings.llm_api_key.get_secret_value():
        return []
    try:
        raw = await schedule_parser._default_chat(
            settings,
            [
                {"role": "system", "content": _LLM_EXPAND_INSTRUCTION},
                {
                    "role": "user",
                    "content": (
                        f"当前查询：{text}\n"
                        f"对话上下文：{context_text or '无'}"
                    ),
                },
            ],
        )
        data = json.loads(_CODE_FENCE.sub("", raw.strip()))
    except Exception as exc:  # noqa: BLE001 - 扩展失败不影响原检索
        logger.info("email_keyword_expand_failed", extra={"error": type(exc).__name__})
        return []
    values = data.get("keywords") if isinstance(data, dict) else None
    if not isinstance(values, list):
        return []
    return [str(value).strip() for value in values if str(value).strip()][:5]


async def expand_keywords(text: str, context_text: str = "") -> list[str]:
    """供编排器在低信息查询时直接复用上下文扩展。"""
    return await _expand_keywords(text, context_text)


_CODE_FENCE = re.compile(r"^```(?:json)?\s*|\s*```$", re.IGNORECASE)

_LOCAL_SYNONYMS: dict[str, list[str]] = {
    "失物招领": ["失物认领", "失物", "遗失物品", "寻物启事", "lost and found"],
    "失物认领": ["失物招领", "失物", "遗失物品", "寻物启事"],
    "考试": ["考试", "exam", "测验", "测试"],
    "作业": ["作业", "homework", "assignment"],
    "讲座": ["讲座", "talk", "seminar", "论坛"],
    "选课": ["选课", "课程", "course"],
    "奖学金": ["奖学金", "scholarship"],
    "实习": ["实习", "internship", "校招"],
}


def _local_expansion(keyword: str) -> list[str]:
    """常见校园词的确定性同义词，避免模型扩展跑偏。"""
    terms: list[str] = []
    for word, values in _LOCAL_SYNONYMS.items():
        if word in keyword:
            terms.extend(values)
    return list(dict.fromkeys(terms))[:8]


_CONTEXT_HINTS: dict[str, list[str]] = {
    "丢": ["失物", "失物认领", "遗失", "丢失", "寻物"],
    "失物": ["失物", "失物认领", "遗失", "寻物"],
    "充电线": ["失物", "失物认领", "遗失", "寻物"],
    "考试": ["考试", "exam", "测验"],
    "作业": ["作业", "homework", "assignment"],
    "面试": ["面试", "interview"],
    "选课": ["选课", "课程", "course"],
    "奖学金": ["奖学金", "scholarship"],
}


def context_keywords(context_text: str) -> list[str]:
    """从最近对话里提取确定性检索词，避免“查查邮件”丢失上下文。"""
    terms: list[str] = []
    for word, values in _CONTEXT_HINTS.items():
        if word in context_text:
            terms.extend(values)
    return list(dict.fromkeys(terms))[:10]


_FUZZY_STOP = {
    "邮件",
    "通知",
    "消息",
    "提醒",
    "相关",
    "关于",
    "最新",
    "今天",
    "明天",
    "本周",
    "下周",
    "日程",
    "安排",
    "有没有",
    "有没",
}


def _fuzzy_tokens(keyword: str) -> list[str]:
    """把关键词拆成 2 字片段，做保守的模糊兜底。"""
    tokens: list[str] = []
    for term in re.findall(r"[一-龥A-Za-z0-9]{2,}", keyword or ""):
        if term in _FUZZY_STOP:
            continue
        if len(term) <= 2:
            tokens.append(term)
            continue
        for index in range(len(term) - 1):
            gram = term[index : index + 2]
            if gram not in _FUZZY_STOP:
                tokens.append(gram)
    return list(dict.fromkeys(tokens))[:12]


def _fuzzy_score(hit: EmailHit, tokens: list[str]) -> int:
    email = hit.email
    assessment = hit.assessment
    text = " ".join(
        [
            email.subject or "",
            email.sender_name or "",
            email.sender_address or "",
            email.snippet or "",
            assessment.summary if assessment and assessment.summary else "",
            assessment.why_text if assessment and assessment.why_text else "",
        ]
    )
    return sum(1 for token in tokens if token in text)


def _sort_fuzzy(hits: list[EmailHit], tokens: list[str]) -> list[EmailHit]:
    return sorted(
        hits,
        key=lambda hit: (
            _fuzzy_score(hit, tokens),
            hit.email.received_at,
        ),
        reverse=True,
    )


def _time_filtered(hits: list[EmailHit], query: EmailQuery) -> list[EmailHit]:
    """按活动时间过滤：默认只留未截止/未结束的，未知时间最后兜底。"""
    if not (query.active_only or query.show_expired):
        return hits
    now = query.now or datetime.now(TZ)
    opened: list[tuple[datetime, EmailHit]] = []
    unknown: list[EmailHit] = []
    expired: list[tuple[datetime, EmailHit]] = []
    for hit in hits:
        info = email_time_scope.time_info(hit.email, now)
        if info.status == "open" and info.open_at is not None:
            if query.activity_from and info.open_at < query.activity_from:
                continue
            if query.activity_to and info.open_at >= query.activity_to:
                continue
            opened.append((info.open_at, hit))
        elif info.status == "unknown":
            unknown.append(hit)
        elif info.last_at is not None:
            if query.activity_from and info.last_at < query.activity_from:
                continue
            if query.activity_to and info.last_at >= query.activity_to:
                continue
            expired.append((info.last_at, hit))

    if query.active_only:
        if opened:
            opened.sort(key=lambda pair: pair[0])
            return [hit for _, hit in opened]
        # 没读到时间的邮件仍然可能是有效通知；只在前三封里提示用户点开确认。
        return unknown[:3]
    expired.sort(key=lambda pair: pair[0], reverse=True)
    return [hit for _, hit in expired]


async def search_emails(
    session: AsyncSession,
    user: User,
    query: EmailQuery,
    *,
    text: str = "",
    context_text: str = "",
) -> tuple[list[EmailHit], bool]:
    """执行结构化检索；无结果时做一次语义扩展。"""
    hits = await _run_query(session, user, query)
    used_semantic = False
    if not hits and query.keyword:
        local_terms = _local_expansion(query.keyword)
        if local_terms:
            hits = await _run_query(
                session,
                user,
                replace(query, keyword=" ".join(local_terms)),
            )
            used_semantic = bool(hits)
    if not hits and query.keyword:
        tokens = _fuzzy_tokens(query.keyword)
        if tokens:
            fuzzy_query = replace(query, keyword=" ".join(tokens))
            fuzzy_hits = await _run_query(session, user, fuzzy_query)
            if fuzzy_hits:
                hits = _sort_fuzzy(fuzzy_hits, tokens)
                used_semantic = True
    if not hits and query.keyword:
        expanded = await _expand_keywords(text or query.keyword, context_text)
        if expanded:
            expanded_query = replace(query, keyword=" ".join(expanded))
            hits = await _run_query(session, user, expanded_query)
            used_semantic = bool(hits)
    return hits[:MAX_RESULTS], used_semantic


async def _run_query(
    session: AsyncSession,
    user: User,
    query: EmailQuery,
) -> list[EmailHit]:
    statement = (
        select(Email, EmailAssessment)
        .join(Mailbox, Mailbox.id == Email.mailbox_id)
        .outerjoin(EmailAssessment, EmailAssessment.email_id == Email.id)
        .where(Mailbox.user_id == user.id)
    )
    conditions = []
    if query.keyword:
        conditions.extend(_keyword_conditions(query.keyword))
    if query.sender:
        pattern = f"%{query.sender}%"
        conditions.append(
            or_(
                Email.sender_name.ilike(pattern),
                Email.sender_address.ilike(pattern),
            )
        )
    if query.date_from is not None:
        conditions.append(Email.received_at >= query.date_from)
    if query.date_to is not None:
        conditions.append(Email.received_at < query.date_to)
    if query.unread:
        conditions.append(Email.is_read_in_provider.is_(False))
    if query.attachments:
        conditions.append(Email.has_attachments.is_(True))
    if query.no_attachments:
        conditions.append(Email.has_attachments.is_(False))
    if query.important_only:
        conditions.append(EmailAssessment.importance == "important")
    if query.urgent_only:
        conditions.append(EmailAssessment.urgency.in_(("urgent", "today")))
    if query.pending_only:
        conditions.append(Email.status.in_(("pending", "received")))
    if conditions:
        statement = statement.where(and_(*conditions))

    if query.sort == "oldest":
        statement = statement.order_by(Email.received_at.asc())
    elif query.sort == "important":
        statement = statement.order_by(
            func.coalesce(EmailAssessment.score, -1).desc(),
            func.coalesce(EmailAssessment.urgency_score, 0.0).desc(),
            Email.received_at.desc(),
        )
    else:
        statement = statement.order_by(Email.received_at.desc())

    limit = (
        ACTIVE_CANDIDATE_LIMIT
        if query.active_only or query.show_expired
        else CANDIDATE_LIMIT
    )
    rows = (await session.execute(statement.limit(limit))).all()
    hits = [
        EmailHit(email=email, assessment=assessment)
        for email, assessment in rows
    ]
    return _time_filtered(hits, query)


def _flag_text(hit: EmailHit) -> str:
    flags: list[str] = []
    if not hit.email.is_read_in_provider:
        flags.append("📩未读")
    if hit.email.has_attachments:
        flags.append("📎附件")
    if hit.assessment:
        if hit.assessment.importance == "important":
            flags.append("⭐重要")
        if hit.assessment.urgency in ("urgent", "today"):
            flags.append("🔥紧急")
    return "·".join(flags)


def format_hit(
    hit: EmailHit,
    index: int,
    summary_limit: int = 80,
    time_hint: str = "",
) -> str:
    """单条邮件结果：日期、发件人、主题、AI 摘要。"""
    email = hit.email
    received = email.received_at
    if received.tzinfo is None:
        received = received.replace(tzinfo=UTC)
    when = received.astimezone(TZ).strftime("%m-%d")
    sender = email.sender_name or email.sender_address
    flags = _flag_text(hit)
    suffix = f" [{flags}]" if flags else ""
    summary = ""
    if hit.assessment and hit.assessment.summary:
        summary = hit.assessment.summary.strip()
    elif email.snippet:
        summary = email.snippet.strip()
    line = f"📧 {index}. {when} {sender}｜{email.subject or '（无主题）'}{suffix}"
    if time_hint:
        line += f"\n   ⏱ 时间：{time_hint}"
    if summary:
        line += f"\n   📝 摘要：{summary[:summary_limit]}"
    return line
