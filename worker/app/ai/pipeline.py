"""mail.assess 研判任务的持久化：调用 analyzer 并把结果写入数据库。

每封被研判的邮件都会留下一条 `email_assessments` 记录（成功或失败）；
成功时更新 `emails.analysis_json` / `analysis_source`，并回写
`email_analysis_cache` 供相同正文的邮件复用。
日志只记录 email_id 与错误类型，不记录邮件内容或模型输出。
"""

from __future__ import annotations

import asyncio
import hashlib
import logging
import re
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta

from shared.contracts.queue_messages import (
    ASSESS_SCHEMA_VERSION,
    AssessmentRequest,
)
from shared.db.models import Email, EmailAssessment, EmailAttachment
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from worker.app.ai.analyzer import (
    PROMPT_VERSION,
    AnalysisError,
    AnalysisResult,
    analyze_email,
)
from worker.app.ai.few_shot import load_few_shot_examples
from worker.app.ai.qr import decode_qr_links
from worker.app.core.config import WorkerSettings
from worker.app.pipeline.analysis import (
    normalize_body_text,
    store_analysis_result,
)

logger = logging.getLogger(__name__)

STATUS_SUCCESS = "success"
STATUS_FAILED = "failed"
STATUS_SKIPPED = "skipped"

Analyzer = Callable[..., Awaitable[AnalysisResult]]

#: 属于「硬截止」的时间类型（SKILL times.type）；用于计算紧急性。
DEADLINE_TIME_TYPES = {"registration", "payment", "reply", "deadline"}
#: 无硬截止但需要收件人做决定/回复时，紧急性至少给到 today。
_REPLY_INTENTS = {"需审批", "需决策", "需回复"}
#: 四象限里「重要」档位（重要性维度）。
_IMPORTANT_LEVELS = {"important"}
#: 四象限里「紧急」档位（紧急性维度）。
_URGENT_LEVELS = {"urgent", "today"}

#: 课程 / 考试类邮件的重要性加分（0–100 制）。
IMPORTANCE_BOOST_POINTS = 15
#: 课程 / 考试相关中文关键词（子串匹配）。
#: 避免「课程」「教学」「期中」「期末」这类过宽词，防止讲座摘要、
#: 教学楼地点、期中后活动把普通邮件误判成课程/考试邮件。
_COURSE_EXAM_KEYWORDS = (
    "选课",
    "退课",
    "补选",
    "课表查询",
    "课表发布",
    "课表更新",
    "课表调整",
    "上课",
    "调课通知",
    "停课通知",
    "补课",
    "开课通知",
    "课程安排",
    "课程通知",
    "课程作业",
    "课程论文",
    "课程考试",
    "课程成绩",
    "期中考试",
    "期末考试",
    "补考",
    "缓考",
    "考场安排",
    "考场信息",
    "考场查询",
    "监考",
    "考试安排",
    "考试通知",
    "考试时间",
    "考试地点",
    "考试成绩",
    "考试科目",
    "成绩公布",
    "成绩查询",
    "成绩复核",
    "成绩录入",
    "平时成绩",
    "绩点",
    "实验报告",
    "任课",
    "教学安排",
    "教学计划",
    "教学通知",
    "作业提交",
    "作业要求",
    "作业截止",
    "提交作业",
)
#: 课程 / 考试相关英文关键词；按单词边界匹配，避免 exam 命中 example、
#: final 命中 Grand Final。transcript 常见于交换申请材料，不纳入。
_COURSE_EXAM_PATTERN = re.compile(
    r"\b(?:exam|quiz|assignment|coursework|grade)\b"
    r"|\bcourse\s+(?:registration|schedule|selection|assignment|exam|grade)s?\b",
    re.IGNORECASE,
)
#: 老师 / 助教发件人的显示名关键词。
_TEACHER_NAME_KEYWORDS = (
    "老师",
    "教师",
    "教授",
    "讲师",
    "助教",
    "辅导员",
    "导师",
    "班主任",
    "teacher",
    "professor",
    "lecturer",
    "instructor",
    "teaching assistant",
)
#: 单独的 TA / Prof 需要按单词边界匹配，避免 TATA 之类的误判。
_TEACHER_NAME_PATTERN = re.compile(r"\b(?:TA|Prof)\b", re.IGNORECASE)
#: 老师 / 助教邮箱地址的本地部分；用分隔符或数字收尾，避免 tanaka 误判。
_TEACHER_ADDRESS_PATTERN = re.compile(
    r"(?:^|[._-])(?:ta|teacher|faculty|instructor|lecturer|professor|tutor|assistant)"
    r"(?:[._-]|\d|$)",
    re.IGNORECASE,
)


@dataclass(frozen=True)
class AssessmentOutcome:
    """一条研判任务的处理结果。"""

    email_id: str
    status: str
    importance: str | None = None
    score: int | None = None


@dataclass(frozen=True)
class AssessmentDerivation:
    """从完整研判 JSON 派生的四象限结论。"""

    importance: str
    score: int
    confidence: float
    summary: str
    why_text: str
    topics: list[str]
    urgency: str
    urgency_score: float
    decision: str
    extracted: dict[str, object]
    #: 规则加分（0–100 制）；0 表示未命中课程/考试/老师规则。
    boost: int = 0
    #: 命中的加分规则，如 course_exam、teacher 或两者组合。
    boost_reason: str | None = None


def _importance_for(impact: float) -> str:
    """把（含规则加分的）错过影响分映射为重要性等级。

    Args:
        impact: 0–1 的影响分；调用方需先应用规则加分。

    Returns:
        important / normal / low。

    分档：≥0.70 重要、>0.40 普通、≤0.40 低。
    """
    if impact >= 0.7:
        return "important"
    if impact > 0.4:
        return "normal"
    return "low"


def _collect_times(guess: dict[str, object]) -> list[dict[str, object]]:
    """收集顶层与各事件内的全部时间项。"""
    times = [
        item for item in (guess.get("times") or []) if isinstance(item, dict)
    ]
    for event in guess.get("events") or []:
        if isinstance(event, dict):
            times.extend(
                item
                for item in event.get("times") or []
                if isinstance(item, dict)
            )
    return times


def _course_exam_texts(guess: dict[str, object]) -> list[str]:
    """收集用于判断课程/考试的标题类文本，不读长摘要与备注。"""
    texts = [str(guess.get("summary") or "")]
    for item in guess.get("key_points") or []:
        if isinstance(item, dict):
            texts.append(str(item.get("subject") or ""))
    for event in guess.get("events") or []:
        if isinstance(event, dict):
            texts.append(str(event.get("summary") or ""))
            for item in event.get("key_points") or []:
                if isinstance(item, dict):
                    texts.append(str(item.get("subject") or ""))
    for item in _collect_times(guess):
        texts.append(str(item.get("raw") or ""))
    return [text for text in texts if text]


def _matches_course_or_exam(data: dict[str, object]) -> bool:
    """判断研判 JSON 的标题类信息是否涉及课程或考试。"""
    guess = data.get("guess")
    if not isinstance(guess, dict):
        return False
    texts = _course_exam_texts(guess)
    source = data.get("source")
    if isinstance(source, dict):
        texts.append(str(source.get("subject") or ""))
    haystack = " ".join(text for text in texts if text)
    if any(keyword in haystack for keyword in _COURSE_EXAM_KEYWORDS):
        return True
    return bool(_COURSE_EXAM_PATTERN.search(haystack))


def _matches_teacher_sender(
    data: dict[str, object],
    sender_name: str,
    sender_address: str,
) -> bool:
    """判断发件人显示名或邮箱地址是否命中老师/助教关键词。"""
    source = data.get("source")
    sender = source.get("from") if isinstance(source, dict) else None
    if isinstance(sender, dict):
        name = str(sender.get("name") or sender_name or "")
        address = str(sender.get("address") or sender_address or "")
    else:
        name = sender_name
        address = sender_address
    lowered = name.lower()
    if any(keyword in lowered for keyword in _TEACHER_NAME_KEYWORDS):
        return True
    if _TEACHER_NAME_PATTERN.search(name):
        return True
    local_part = address.split("@", 1)[0]
    return bool(_TEACHER_ADDRESS_PATTERN.search(local_part))


def _importance_boost(
    data: dict[str, object],
    sender_name: str,
    sender_address: str,
) -> tuple[int, str | None]:
    """计算重要性规则加分；多条件命中只加一次。

    Returns:
        (加分, 命中的规则名)；未命中时为 (0, None)。
    """
    reasons: list[str] = []
    if _matches_course_or_exam(data):
        reasons.append("course_exam")
    if _matches_teacher_sender(data, sender_name, sender_address):
        reasons.append("teacher")
    if not reasons:
        return 0, None
    return IMPORTANCE_BOOST_POINTS, "+".join(reasons)


def derive_assessment(
    data: dict[str, object],
    *,
    received_at: str = "",
    sender_name: str = "",
    sender_address: str = "",
) -> AssessmentDerivation:
    """从完整研判 JSON 派生重要性、紧急性与分流决策。

    只依赖 `guess` 与 `overall_confidence`，可对已存分析结果重复调用；
    调整分档规则后可据此批量重判历史邮件，无需重新调用大模型。

    课程/考试或老师/助教发件人的邮件会在原始影响分上加
    `IMPORTANCE_BOOST_POINTS` 分（封顶 100），其余邮件保持不变。

    Args:
        data: skill 输出的完整研判 JSON（source / guess / overall_confidence）。
        received_at: 收件时间兜底（ISO8601）；优先使用 data.source.received_at。
        sender_name: 发件人显示名兜底；优先使用 data.source.from.name。
        sender_address: 发件人地址兜底；优先使用 data.source.from.address。

    Returns:
        可直接写入 email_assessments 的派生结论。

    Raises:
        KeyError: 缺少 guess / intent / missed_impact 等必要字段。
        TypeError: 字段类型不符合预期。
        ValueError: 数值无法转换。
    """
    guess = data["guess"]
    if not isinstance(guess, dict):
        raise TypeError("研判 JSON 的 guess 不是对象")
    raw_impact = float(guess["missed_impact"]["score"])
    boost, boost_reason = _importance_boost(
        data, sender_name, sender_address
    )
    impact = min(1.0, raw_impact + boost / 100)
    primary_intent = str(guess["intent"]["primary"])
    importance = _importance_for(impact)
    # 多事件邮件（guess.events）的时间登记在各事件内：并集后统一参与
    # 紧急性计算。
    times = _collect_times(guess)
    source = data.get("source")
    source_received_at = ""
    if isinstance(source, dict):
        source_received_at = str(source.get("received_at") or "")
    urgency, urgency_score = _urgency_for(
        times, source_received_at or received_at, primary_intent
    )
    confidence = float(data["overall_confidence"])
    interest = guess.get("interest_points") or {}
    topics = (
        list(interest.get("tags") or []) if isinstance(interest, dict) else []
    )
    return AssessmentDerivation(
        importance=importance,
        score=int(round(impact * 100)),
        confidence=confidence,
        summary=str(guess["summary"]),
        why_text=str(guess["missed_impact"]["description"]),
        topics=topics,
        urgency=urgency,
        urgency_score=urgency_score,
        decision=_decision_for(importance, urgency, confidence, primary_intent),
        extracted={"intent": guess["intent"], "times": times},
        boost=boost,
        boost_reason=boost_reason,
    )


def _enrich_analysis_json(
    data: dict[str, object],
    derived: AssessmentDerivation,
) -> dict[str, object]:
    """把四象限派生结果写回分析 JSON 的顶层 `assessment` 键。

    这样分析结果 JSON 自包含：`guess` 是 skill 的语义抽取，
    `assessment` 是 worker 派生的分流结论，均可独立审计。
    """
    enriched = dict(data)
    enriched["assessment"] = {
        "importance": derived.importance,
        "score": derived.score,
        "urgency": derived.urgency,
        "urgency_score": derived.urgency_score,
        "decision": derived.decision,
        "boost": derived.boost,
        "boost_reason": derived.boost_reason,
    }
    return enriched


def apply_derivation(
    assessment: EmailAssessment,
    data: dict[str, object],
    derived: AssessmentDerivation,
) -> None:
    """把派生结论写入研判记录，并刷新 analysis_json 的 assessment 键。

    Args:
        assessment: 待更新的研判记录。
        data: 模型原始输出（完整研判 JSON）。
        derived: derive_assessment 的返回值。
    """
    assessment.importance = derived.importance
    assessment.score = derived.score
    assessment.confidence = derived.confidence
    assessment.summary = derived.summary
    assessment.why_text = derived.why_text
    assessment.topics = derived.topics
    assessment.urgency = derived.urgency
    assessment.urgency_score = derived.urgency_score
    assessment.decision = derived.decision
    assessment.analysis_json = _enrich_analysis_json(data, derived)
    assessment.extracted = derived.extracted


def _parse_utc(value: str) -> datetime | None:
    """解析 ISO8601 时间并统一到 UTC；失败返回 None。"""
    if not value:
        return None
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except (ValueError, TypeError):
        return None
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=UTC)
    return parsed.astimezone(UTC)


def _deadline_datetime(time_item: dict[str, object]) -> datetime | None:
    """取一条时间的截止时刻；point 用 start_*，range 用 end_*。"""
    kind = time_item.get("kind")
    if kind == "range":
        date = time_item.get("end_date") or time_item.get("start_date")
        clock = time_item.get("end_time")
    else:
        date = time_item.get("start_date")
        clock = time_item.get("start_time")
    if not isinstance(date, str) or not date:
        return None
    if isinstance(clock, str) and clock:
        return _parse_utc(f"{date}T{clock}:00")
    # 无时刻的截止按当天 23:59:59 处理（「X 日前」）。
    return _parse_utc(f"{date}T23:59:59")


def _urgency_for(
    times: list[dict[str, object]],
    received_at: str,
    primary_intent: str,
) -> tuple[str, float]:
    """按最早的硬截止时间推算紧急性（四象限横轴）。

    Returns:
        (urgency, urgency_score)。无硬截止时 urgency 为 later，
        但需要审批/决策/回复的邮件至少 today。
    """
    base = _parse_utc(received_at) or datetime.now(UTC)
    earliest: datetime | None = None
    for item in times:
        if item.get("type") not in DEADLINE_TIME_TYPES:
            continue
        deadline = _deadline_datetime(item)
        if deadline is None:
            continue
        if earliest is None or deadline < earliest:
            earliest = deadline

    if earliest is None:
        if primary_intent in _REPLY_INTENTS:
            return "today", 0.5
        return "later", 0.0

    hours = (earliest - base) / timedelta(hours=1)
    if hours < 0:
        return "urgent", 1.0
    if hours <= 24:
        return "urgent", 0.9
    if hours <= 48:
        return "today", 0.7
    if hours <= 168:
        return "this_week", 0.4
    return "later", 0.1


def _decision_for(
    importance: str,
    urgency: str,
    confidence: float,
    primary_intent: str,
) -> str:
    """四象限 → 分流决策（含置信度兜底与通知类保护）。

    判定顺序：置信度不足 → digest；仅知会（通知类）→ digest（不 push
    也不 archive）；其余按「重要性 × 紧急性」四象限落点。
    """
    if confidence < 0.6:
        return "digest"
    if primary_intent == "仅知会":
        return "digest"

    important = importance in _IMPORTANT_LEVELS
    urgent = urgency in _URGENT_LEVELS
    if important and urgent:
        return "push"
    if important or urgent:
        return "digest"
    return "archive"


def _fallback_body_hash(email: Email) -> str:
    """历史邮件没有哈希时，按与入库一致的规则补算。"""
    body = normalize_body_text(email.body_text or "")
    if not body:
        body = f"subject:{(email.subject or '').strip()}"
    return hashlib.sha256(body.encode("utf-8")).hexdigest()


async def _upsert_assessment(
    session: AsyncSession,
    email: Email,
    settings: WorkerSettings,
    result: AnalysisResult | None,
) -> EmailAssessment:
    """写入或更新该邮件的研判记录。"""
    assessment = await session.scalar(
        select(EmailAssessment).where(EmailAssessment.email_id == email.id)
    )
    now = datetime.now(UTC)
    if assessment is None:
        assessment = EmailAssessment(
            email_id=email.id,
            importance="normal",
            score=0,
            confidence=0.0,
            decision="digest",
            urgency="later",
            urgency_score=0.0,
            assessed_at=now,
        )
        session.add(assessment)

    assessment.model_version = (
        result.model if result is not None else settings.llm_model
    )
    assessment.prompt_version = PROMPT_VERSION
    assessment.assessed_at = now

    if result is None:
        assessment.status = STATUS_FAILED
        assessment.analysis_json = None
        assessment.why_text = "AI 研判失败，邮件保留待人工查看"
        return assessment

    received_at = email.received_at
    if received_at is not None and received_at.tzinfo is None:
        received_at = received_at.replace(tzinfo=UTC)
    derived = derive_assessment(
        result.data,
        received_at=received_at.isoformat() if received_at else "",
        sender_name=email.sender_name or "",
        sender_address=email.sender_address or "",
    )
    apply_derivation(assessment, result.data, derived)
    assessment.latency_ms = result.latency_ms
    assessment.status = STATUS_SUCCESS
    return assessment


async def process_assessment(
    payload: dict[str, object],
    *,
    session: AsyncSession,
    settings: WorkerSettings,
    analyzer: Analyzer = analyze_email,
) -> AssessmentOutcome:
    """处理一条 mail.assess 消息。

    Args:
        payload: 队列消息体（AssessmentRequest 契约）。
        session: 数据库会话；成功/失败路径由本函数提交。
        settings: Worker 配置（大模型参数）。
        analyzer: 研判函数，测试时可替换。

    Returns:
        处理结果；邮件已研判过或不存在时为 skipped。

    Raises:
        ValueError: 消息格式错误或版本不支持（不可恢复）。
    """
    request = AssessmentRequest.from_payload(payload)
    if request.schema_version != ASSESS_SCHEMA_VERSION:
        raise ValueError(f"不支持的研判消息版本：{request.schema_version}")

    email = await session.get(Email, request.email_id)
    if email is None or email.analysis_source is not None:
        return AssessmentOutcome(email_id=request.email_id, status=STATUS_SKIPPED)

    attachments = list(
        await session.scalars(
            select(EmailAttachment).where(
                EmailAttachment.email_id == email.id
            )
        )
    )
    # 只把真正的附件名给模型；正文内嵌图片（cid）不作为附件描述。
    names = [
        attachment.filename
        for attachment in attachments
        if not attachment.content_id
    ]
    image_bytes = [
        attachment.content
        for attachment in attachments
        if (attachment.content_type or "").startswith("image/")
        and attachment.content
    ]
    qr_links = await asyncio.to_thread(
        decode_qr_links, image_bytes, email.body_html or ""
    )
    few_shot_examples = await load_few_shot_examples(
        session,
        email.subject or "",
        email.body_text or "",
        exclude_email_id=email.id,
    )
    sender = email.sender_name or email.sender_address or ""
    if email.sender_name and email.sender_address:
        sender = f"{email.sender_name} <{email.sender_address}>"
    received_at = email.received_at
    if received_at is not None and received_at.tzinfo is None:
        received_at = received_at.replace(tzinfo=UTC)

    try:
        result = await analyzer(
            settings,
            subject=email.subject or "",
            sender=sender,
            received_at=received_at.isoformat() if received_at else "",
            attachment_names=names,
            body_text=email.body_text or "",
            sender_name=email.sender_name,
            sender_address=email.sender_address or "",
            qr_links=qr_links,
            few_shot_examples=few_shot_examples,
        )
    except AnalysisError as exc:
        logger.warning(
            "assessment_failed",
            extra={
                "email_id": email.id,
                "error_type": type(exc).__name__,
                "error": str(exc),
            },
        )
        await _upsert_assessment(session, email, settings, None)
        await session.commit()
        return AssessmentOutcome(email_id=email.id, status=STATUS_FAILED)

    assessment = await _upsert_assessment(session, email, settings, result)
    email.analysis_json = assessment.analysis_json
    email.analysis_source = "ai"
    if email.status == "received":
        email.status = "pending"

    body_hash = email.body_sha256 or _fallback_body_hash(email)
    email.body_sha256 = body_hash
    await store_analysis_result(
        session,
        body_sha256=body_hash,
        analysis=result.data,
        model_version=result.model,
    )
    await session.commit()

    logger.info(
        "assessment_succeeded",
        extra={
            "email_id": email.id,
            "importance": assessment.importance,
            "latency_ms": result.latency_ms,
        },
    )
    return AssessmentOutcome(
        email_id=email.id,
        status=STATUS_SUCCESS,
        importance=assessment.importance,
        score=assessment.score,
    )
