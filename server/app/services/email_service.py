"""邮件查询服务：只读当前用户已入库的邮件，以及简单的邮件操作。"""

from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from email.message import EmailMessage
from email.policy import SMTP
from email.utils import formataddr, formatdate
from zoneinfo import ZoneInfo

from shared.db.models import (
    CalendarEvent,
    Email,
    EmailAction,
    EmailAssessment,
    EmailAttachment,
    EmailFeedback,
    Mailbox,
    ProfileTopic,
    User,
)
from sqlalchemy import func, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.errors import NotFoundError
from app.schemas.email import (
    EmailAttachmentInfo,
    EmailDetailResponse,
    EmailDigestResponse,
    EmailListItem,
)
from app.schemas.schedule import ScheduleCreate
from app.services import (
    archive_digest_service,
    email_recommend,
    profile_service,
    schedule_service,
)
from app.services.email_html import oversized_cid_ids, render_original_html

MAX_EMAILS = 200
LOCAL_TZ = ZoneInfo("Asia/Shanghai")

#: 日程类型 → 中文标签与颜色（颜色用于 ICS/前端，iOS 原生事件颜色不开放）。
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
_TIME_KIND = {
    "exam": "exam",
    "payment": "payment",
    "event": "activity",
    "effective": "academic",
}
_MEETING_WORDS = (
    "zoom",
    "teams",
    "meeting",
    "webex",
    "腾讯会议",
    "飞书",
    "钉钉",
    "线上会议",
)

#: 邮件操作对应的状态：归档 / 重要待处理。
ACTION_STATUS = {
    "archive": "archived",
    "important": "pending",
    "complete": "handled",
    "delete": "deleted",
    "not_interested": "archived",
}


@dataclass(slots=True)
class ActionResult:
    """邮件操作结果；todo 额外返回是否建了日程。"""

    status: str
    schedule_created: bool = False
    missing_time: bool = False

#: 待办自动建日程时采用的时间置信度阈值（与详情页一致）。
TODO_TIME_CONFIDENCE = 0.9

#: HTML 中引用的 cid 图片；这类内嵌图只用于原文还原，不作为附件展示。
_CID_REF_RE = re.compile(r"cid:([^\"'\s>)]+)", re.IGNORECASE)

#: 附件/邮件文件名中不允许出现的字符。
_FILENAME_ILLEGAL_RE = re.compile(r'[\\/:*?"<>|\r\n\t]')


def _visible_attachments(
    attachments: list[EmailAttachment], body_html: str
) -> list[EmailAttachment]:
    """过滤正文引用的内嵌图片，只保留真正的附件。

    发件人抬头、页脚等图片通常以 cid 内嵌在正文里，会在原文中渲染，
    不应重复出现在附件列表；因过大未能内联的图片仍保留在附件列表，
    保证用户能拿到原图。
    """
    referenced = {
        match.group(1).strip().strip("<>").lower()
        for match in _CID_REF_RE.finditer(body_html or "")
    }
    if not referenced:
        return list(attachments)
    oversized = oversized_cid_ids(body_html or "", attachments)
    return [
        attachment
        for attachment in attachments
        if not (
            attachment.content_id
            and attachment.content_id.lower() in referenced
            and attachment.content_id.lower() not in oversized
        )
    ]


def _analysis_times(email: Email) -> list[dict[str, object]]:
    """读取研判 JSON 里的时间条目（顶层 + events 内）。"""
    analysis = email.analysis_json
    if not isinstance(analysis, dict):
        return []
    guess = analysis.get("guess")
    if not isinstance(guess, dict):
        return []
    times: list[object] = list(guess.get("times") or [])
    for event in guess.get("events") or []:
        if isinstance(event, dict):
            times.extend(event.get("times") or [])
    return [item for item in times if isinstance(item, dict)]


def _activity_at(item: dict[str, object]) -> datetime | None:
    """把时间条目转成本地时区的活动时间；只有日期时按当天 23:59。"""
    date_text = item.get("end_date") or item.get("start_date")
    if not isinstance(date_text, str) or not date_text:
        return None
    clock_text = item.get("end_time") or item.get("start_time")
    clock = clock_text if isinstance(clock_text, str) and clock_text else "23:59"
    try:
        parsed = datetime.fromisoformat(f"{date_text}T{clock}:00")
    except ValueError:
        return None
    return parsed.replace(tzinfo=LOCAL_TZ)


def _latest_activity(email: Email) -> datetime | None:
    """取邮件里最晚的活动时间；没有可用时间时返回 None。"""
    values = [
        value
        for value in (_activity_at(item) for item in _analysis_times(email))
        if value is not None
    ]
    return max(values) if values else None


def _has_analysis_time(email: Email) -> bool:
    """研判 JSON 是否至少包含一个可解析日期。"""
    return any(_activity_at(item) is not None for item in _analysis_times(email))


def _mark_archived(email: Email, at: datetime | None = None) -> None:
    """统一记录归档时间；重复归档不覆盖首次时间。"""
    if email.archived_at is None:
        email.archived_at = at or datetime.now(UTC)


def _clear_archived(email: Email) -> None:
    """邮件恢复待处理时清除归档时间。"""
    email.archived_at = None


async def archive_expired_pending(
    session: AsyncSession, user: User
) -> int:
    """把已过最后活动时间的待处理邮件自动归档。"""
    rows = await session.scalars(
        select(Email)
        .join(Mailbox, Mailbox.id == Email.mailbox_id)
        .where(Mailbox.user_id == user.id, Email.status == "pending")
    )
    now = datetime.now(LOCAL_TZ)
    changed = 0
    for email in rows:
        latest = _latest_activity(email)
        if latest is None or latest >= now:
            continue
        email.status = "archived"
        _mark_archived(email)
        email.archive_reason_text = "活动已经结束，自动归档。"
        session.add(
            EmailAction(
                email_id=email.id,
                user_id=user.id,
                action="auto_archive",
            )
        )
        changed += 1
    if changed:
        await session.commit()
    return changed


def _missed_impact_score(email: Email) -> float:
    """读取研判 JSON 的错过风险分数；缺失按 0 处理。"""
    analysis = email.analysis_json
    if not isinstance(analysis, dict):
        return 0.0
    guess = analysis.get("guess")
    if not isinstance(guess, dict):
        return 0.0
    impact = guess.get("missed_impact")
    if not isinstance(impact, dict):
        return 0.0
    try:
        return max(0.0, min(1.0, float(impact.get("score") or 0.0)))
    except (TypeError, ValueError):
        return 0.0


def _is_critical(
    email: Email,
    assessment: EmailAssessment | None,
) -> bool:
    """重要或错过风险大的邮件不进入 AI 推荐评价。"""
    if assessment is not None:
        if assessment.importance == "important":
            return True
        if assessment.urgency in {"urgent", "today"}:
            return True
    return _missed_impact_score(email) >= 0.7


def _archive_reason_code(action: str | None) -> str | None:
    if action == "ai_archive":
        return "ai"
    if action == "auto_archive":
        return "auto"
    if action in {"archive", "not_interested"}:
        return "manual"
    return None


async def list_emails(
    session: AsyncSession,
    user: User,
    mailbox_id: str | None = None,
    limit: int = MAX_EMAILS,
) -> tuple[list[EmailListItem], int]:
    """列出当前用户的邮件（跨其所有绑定邮箱），按收件时间倒序。"""
    limit = max(1, min(limit, MAX_EMAILS))
    await archive_expired_pending(session, user)
    has_real_attachment = (
        select(EmailAttachment.id)
        .where(
            EmailAttachment.email_id == Email.id,
            EmailAttachment.content_id.is_(None),
        )
        .exists()
    )
    base = (
        select(
            Email,
            Mailbox.address,
            has_real_attachment.label("has_attachments"),
            EmailAssessment,
        )
        .join(Mailbox, Mailbox.id == Email.mailbox_id)
        .outerjoin(EmailAssessment, EmailAssessment.email_id == Email.id)
        .where(Mailbox.user_id == user.id, Email.status != "deleted")
    )
    if mailbox_id:
        base = base.where(Email.mailbox_id == mailbox_id)

    profile_topics = set(
        await session.scalars(
            select(ProfileTopic.topic_code).where(ProfileTopic.user_id == user.id)
        )
    )
    action_rows = (
        await session.execute(
            select(EmailAction.email_id, EmailAction.action)
            .where(
                EmailAction.user_id == user.id,
                EmailAction.action.in_(
                    ("archive", "auto_archive", "ai_archive", "not_interested")
                ),
            )
            .order_by(EmailAction.created_at.desc())
        )
    ).all()
    archive_actions: dict[str, str] = {}
    for email_id, action in action_rows:
        archive_actions.setdefault(email_id, action)

    total = await session.scalar(
        select(func.count()).select_from(base.subquery())
    )
    rows = (
        await session.execute(
            base.order_by(Email.received_at.desc()).limit(limit)
        )
    ).all()

    snapshot = await profile_service.summary_for_prompt(session, user)
    signals = email_recommend.ProfileSignals.from_snapshot(snapshot)
    aliases = await email_recommend.load_topic_aliases(session)
    now = datetime.now(UTC)
    scored_by_id: dict[str, object] = {}
    critical_ids: set[str] = set()
    for email, _address, _has_attachments, assessment in rows:
        if email.status == "archived":
            continue
        if _is_critical(email, assessment):
            critical_ids.add(email.id)
            continue
        item = email_recommend.score_email(
            email, assessment, signals, now, aliases=aliases
        )
        if item is not None and item.band != "reject":
            scored_by_id[email.id] = item
    llm_recommended_ids = set(
        await session.scalars(
            select(EmailAction.email_id)
            .where(
                EmailAction.user_id == user.id,
                EmailAction.action == "ai_recommend",
                EmailAction.created_at >= now - timedelta(days=3),
            )
            .order_by(EmailAction.created_at.desc())
            .limit(10)
        )
    )
    ranked = sorted(
        scored_by_id.values(),
        key=lambda item: (
            item.score + (5 if item.email.id in llm_recommended_ids else 0),
            item.email.received_at,
        ),
        reverse=True,
    )
    recommended = ranked[:3]
    recommended_ids = {item.email.id for item in recommended}
    recommended_reasons: dict[str, str] = {}
    for item in recommended:
        if item.email.id in llm_recommended_ids and item.band not in {
            "recommend",
            "recommend_llm",
        }:
            recommended_reasons[item.email.id] = (
                "规则匹配不确定，AI 进一步判断后认为这封邮件值得推荐。"
            )
        else:
            recommended_reasons[item.email.id] = (
                email_recommend.recommendation_reason(item, signals, now)
            )

    ai_archived_ids: set[str] = set()
    for email, _address, _has_attachments, assessment in rows:
        if email.status not in {"received", "pending"}:
            continue
        if assessment is None or email.id in critical_ids or email.id in recommended_ids:
            continue
        reason = email_recommend.archive_reason(email, assessment, signals, now)
        email.status = "archived"
        if email.archived_at is None:
            email.archived_at = now
        email.archive_reason_text = reason
        session.add(
            EmailAction(
                email_id=email.id,
                user_id=user.id,
                action="ai_archive",
                created_at=now,
            )
        )
        ai_archived_ids.add(email.id)
    if ai_archived_ids:
        await session.commit()
        for email_id in ai_archived_ids:
            archive_actions[email_id] = "ai_archive"

    items = [
        _list_item(
            email,
            address,
            bool(has_attachments),
            assessment.decision if assessment else None,
            importance=assessment.importance if assessment else None,
            urgency=assessment.urgency if assessment else None,
            topics=assessment.topics if assessment else None,
            profile_topics=profile_topics,
            recommended=email.id in recommended_ids,
            ai_recommend_reason=recommended_reasons.get(email.id),
            archive_reason_text=email.archive_reason_text,
            archive_reason=_archive_reason_code(archive_actions.get(email.id)),
        )
        for (
            email,
            address,
            has_attachments,
            assessment,
        ) in rows
    ]
    return items, int(total or 0)


def _analysis_summary(email: Email) -> str:
    """读取研判 JSON 中的一句话摘要；没有研判结果时返回空字符串。"""
    analysis = email.analysis_json
    if not isinstance(analysis, dict):
        return ""
    guess = analysis.get("guess")
    if not isinstance(guess, dict):
        return ""
    summary = guess.get("summary")
    return summary if isinstance(summary, str) else ""


def _list_item(
    email: Email,
    mailbox_address: str,
    has_attachments: bool | None = None,
    decision: str | None = None,
    *,
    importance: str | None = None,
    urgency: str | None = None,
    topics: list[str] | None = None,
    profile_topics: set[str] | None = None,
    auto_archived: bool = False,
    recommended: bool | None = None,
    ai_recommend_reason: str | None = None,
    archive_reason_text: str | None = None,
    archive_reason: str | None = None,
) -> EmailListItem:
    """把 ORM 邮件转换为列表项；SQLite 读出的无时区时间按 UTC 处理。"""
    received_at = email.received_at
    if received_at.tzinfo is None:
        received_at = received_at.replace(tzinfo=UTC)
    topic_list = [item for item in (topics or []) if isinstance(item, str)]
    if recommended is None:
        recommended = (
            bool(topic_list)
            # 只有「重要」不再展示面向非重要邮件的 AI 推荐。
            and importance != "important"
            and email.status != "archived"
            and any(code in (profile_topics or set()) for code in topic_list)
        )
    if archive_reason is None and email.status == "archived":
        archive_reason = "ai" if auto_archived else "manual"
    latest = _latest_activity(email) if email.status == "pending" else None
    return EmailListItem(
        id=email.id,
        mailbox_id=email.mailbox_id,
        mailbox_address=mailbox_address,
        subject=email.subject,
        sender_name=email.sender_name,
        sender_address=email.sender_address,
        snippet=email.snippet,
        analysis_summary=_analysis_summary(email),
        decision=decision,
        importance=importance,
        urgency=urgency,
        topics=topic_list,
        archive_reason=archive_reason,
        archive_reason_text=archive_reason_text or email.archive_reason_text,
        ai_recommended=recommended,
        ai_recommend_reason=ai_recommend_reason,
        activity=email.activity or "active",
        not_interested=bool(email.not_interested),
        completed_at=email.completed_at,
        expired=bool(latest is not None and latest < datetime.now(LOCAL_TZ)),
        received_at=received_at,
        has_attachments=(
            email.has_attachments if has_attachments is None else has_attachments
        ),
        status=email.status,
    )


async def get_attachment(
    session: AsyncSession,
    user: User,
    email_id: str,
    attachment_id: str,
) -> EmailAttachment:
    """读取附件内容；附件必须属于当前用户的邮件。"""
    attachment = await session.scalar(
        select(EmailAttachment)
        .join(Email, Email.id == EmailAttachment.email_id)
        .join(Mailbox, Mailbox.id == Email.mailbox_id)
        .where(
            EmailAttachment.id == attachment_id,
            EmailAttachment.email_id == email_id,
            Mailbox.user_id == user.id,
        )
    )
    if attachment is None:
        raise NotFoundError("附件不存在")
    return attachment


async def get_email(
    session: AsyncSession,
    user: User,
    email_id: str,
    *,
    include_body: bool = True,
) -> EmailDetailResponse:
    """读取一封邮件的完整内容；不属于当前用户时返回 404。

    详情页只需要研判与附件元数据，传 ``include_body=False`` 可跳过正文读取
    与 HTML 图片内联，避免首次打开详情时下载整封原文。
    """
    row = (
        await session.execute(
            select(Email, Mailbox.address)
            .join(Mailbox, Mailbox.id == Email.mailbox_id)
            .where(Email.id == email_id, Mailbox.user_id == user.id)
        )
    ).first()
    if row is None:
        raise NotFoundError("邮件不存在")

    email, address = row
    attachments = (
        await session.scalars(
            select(EmailAttachment)
            .where(EmailAttachment.email_id == email.id)
            .order_by(EmailAttachment.created_at.asc())
        )
    ).all()
    visible = _visible_attachments(list(attachments), email.body_html or "")
    snapshot = await profile_service.summary_for_prompt(session, user)
    signals = email_recommend.ProfileSignals.from_snapshot(snapshot)
    aliases = await email_recommend.load_topic_aliases(session)
    now = datetime.now(UTC)
    recommended = False
    recommend_reason = None
    assessment = await session.scalar(
        select(EmailAssessment).where(EmailAssessment.email_id == email.id)
    )
    if email.status != "archived" and not _is_critical(email, assessment):
        scored = email_recommend.score_email(
            email, assessment, signals, now, aliases=aliases
        )
        if scored is not None:
            recommended = True
            recommend_reason = email_recommend.recommendation_reason(
                scored, signals, now
            )
    action = await session.scalar(
        select(EmailAction.action)
        .where(EmailAction.email_id == email.id)
        .order_by(EmailAction.created_at.desc())
        .limit(1)
    )
    archive_reason = _archive_reason_code(action) if email.status == "archived" else None
    item = _list_item(
        email,
        address,
        bool(visible),
        recommended=recommended,
        ai_recommend_reason=recommend_reason,
        archive_reason_text=email.archive_reason_text,
        archive_reason=archive_reason,
    )
    return EmailDetailResponse(
        **item.model_dump(),
        body_text=email.body_text if include_body else "",
        body_html=(
            render_original_html(email.body_html or "", attachments)
            if include_body
            else ""
        ),
        analysis=email.analysis_json,
        attachments=[
            EmailAttachmentInfo(
                id=attachment.id,
                filename=attachment.filename,
                content_type=attachment.content_type,
                size_bytes=attachment.size_bytes,
            )
            for attachment in visible
        ],
    )


async def _get_owned_email(
    session: AsyncSession, user: User, email_id: str
) -> tuple[Email, list[EmailAttachment]]:
    """读取属于当前用户的邮件及其全部附件；不存在时抛 NotFoundError。"""
    email = await session.scalar(
        select(Email)
        .join(Mailbox, Mailbox.id == Email.mailbox_id)
        .where(Email.id == email_id, Mailbox.user_id == user.id)
    )
    if email is None:
        raise NotFoundError("邮件不存在")
    attachments = list(
        await session.scalars(
            select(EmailAttachment)
            .where(EmailAttachment.email_id == email.id)
            .order_by(EmailAttachment.created_at.asc())
        )
    )
    return email, attachments


def _safe_filename(subject: str, extension: str) -> str:
    """把主题规整为安全的下载文件名；主题为空时使用默认名。"""
    base = re.sub(_FILENAME_ILLEGAL_RE, "", subject).strip()[:60]
    return f"{base or 'email'}.{extension}"


def build_original_eml(
    email: Email, attachments: list[EmailAttachment]
) -> bytes:
    """用入库字段合成一封可下载的 .eml 邮件。

    历史邮件没有保存原始 MIME 字节，这里按 RFC 822 重新组装：
    头部 + text/html 正文 + 全部附件（含 cid 内嵌图），保证用户
    始终能拿到完整原文。合成结果与原始字节可能不完全一致。
    """
    body = EmailMessage(policy=SMTP)
    body.set_content(email.body_text or "")
    if email.body_html:
        body.add_alternative(email.body_html, subtype="html")

    root = EmailMessage(policy=SMTP)
    root["From"] = formataddr((email.sender_name or "", email.sender_address))
    for address in email.recipients or []:
        root["To"] = address
    root["Subject"] = email.subject
    root["Date"] = formatdate(
        email.received_at.timestamp(), localtime=False, usegmt=True
    )
    if email.provider_message_id:
        root["Message-ID"] = email.provider_message_id
    root.make_mixed()
    root.attach(body)

    for attachment in attachments:
        maintype, subtype = _split_content_type(attachment.content_type)
        part = EmailMessage(policy=SMTP)
        part.set_content(
            attachment.content or b"", maintype=maintype, subtype=subtype
        )
        disposition = "inline" if attachment.content_id else "attachment"
        part.add_header(
            "Content-Disposition",
            disposition,
            filename=attachment.filename or "attachment",
        )
        if attachment.content_id:
            part.add_header("Content-ID", f"<{attachment.content_id}>")
        root.attach(part)
    return root.as_bytes()


def _split_content_type(content_type: str) -> tuple[str, str]:
    """把 content_type 拆成 maintype/subtype，非法时回退二进制流。"""
    parts = (content_type or "application/octet-stream").split("/", 1)
    return (parts[0] or "application"), (parts[1] or "octet-stream")


async def get_original_text(
    session: AsyncSession, user: User, email_id: str
) -> tuple[str, str]:
    """读取邮件的完整纯文本，供「复制纯文本」降级使用。

    Returns:
        `(body_text, 建议文件名)`。
    """
    email, _ = await _get_owned_email(session, user, email_id)
    return email.body_text or "", _safe_filename(email.subject, "txt")


async def get_original_eml(
    session: AsyncSession, user: User, email_id: str
) -> tuple[bytes, str]:
    """合成邮件的 .eml 内容，供原文渲染失败时兜底下载。

    Returns:
        `(eml 字节, 建议文件名)`。
    """
    email, attachments = await _get_owned_email(session, user, email_id)
    return (
        build_original_eml(email, attachments),
        _safe_filename(email.subject, "eml"),
    )


def _parse_schedule_time(date: object, clock: object) -> datetime | None:
    """把研判时间的 date/time 转成带北京时区的 datetime；失败返回 None。"""
    if not isinstance(date, str) or not date:
        return None
    clock_text = clock if isinstance(clock, str) else ""
    try:
        if clock_text:
            return datetime.fromisoformat(
                f"{date}T{clock_text}:00"
            ).replace(tzinfo=LOCAL_TZ)
        return datetime.fromisoformat(f"{date}T00:00:00").replace(tzinfo=LOCAL_TZ)
    except ValueError:
        return None


def _detect_kind(time_type: object, text: str) -> str:
    """按时间类型和正文关键词判断日程类型。"""
    value = text.lower()
    rules = (
        ("exam", ("考试", "补考", "考场", "exam")),
        ("payment", ("缴费", "学费", "付费", "payment")),
        ("academic", ("学籍", "教务", "注册", "选课", "培养方案")),
        ("assignment", ("作业", "实验报告", "论文", "draft")),
        ("competition", ("比赛", "竞赛", "contest")),
        ("outdoor", ("户外", "徒步", "露营", "运动会", "跑步")),
        ("activity", ("讲座", "分享会", "社团", "活动")),
    )
    for kind, words in rules:
        if any(word in value for word in words):
            return kind
    return _TIME_KIND.get(str(time_type or ""), "notice")


def _schedule_details(email: Email) -> tuple[str | None, str]:
    """从研判 JSON 提取地点、会议链接、材料、费用与注意事项。"""
    guess = (email.analysis_json or {}).get("guess") or {}
    key_points = [
        item for item in (guess.get("key_points") or []) if isinstance(item, dict)
    ]
    locations = [
        str(item.get("location")).strip()
        for item in key_points
        if item.get("location")
    ]
    channels = [
        str(item.get("channel")).strip()
        for item in key_points
        if item.get("channel")
    ]
    links: list[dict[str, object]] = []
    materials: list[str] = []
    for item in key_points:
        links.extend(
            link for link in (item.get("links") or []) if isinstance(link, dict)
        )
        materials.extend(str(material) for material in item.get("materials") or [])
    fees = [str(item.get("fee")).strip() for item in key_points if item.get("fee")]

    meeting = any(
        any(word in str(link.get("url", "")).lower() for word in _MEETING_WORDS)
        or any(word in str(link.get("description", "")).lower() for word in _MEETING_WORDS)
        for link in links
    )
    location = locations[0] if locations else (channels[0] if channels else None)
    if location is None and meeting:
        location = "线上会议"

    lines: list[str] = []
    summary = guess.get("summary")
    if isinstance(summary, str) and summary.strip():
        lines.append(summary.strip())
    if locations:
        lines.append("地点：" + "；".join(dict.fromkeys(locations)))
    if channels:
        lines.append("参与方式：" + "、".join(dict.fromkeys(channels)))
    for link in links:
        description = str(link.get("description") or "链接").strip()
        url = str(link.get("url") or "").strip()
        if url:
            lines.append(f"{description}：{url}")
    if materials:
        lines.append("材料：" + "、".join(dict.fromkeys(materials)))
    if fees:
        lines.append("费用：" + "、".join(dict.fromkeys(fees)))
    for item in guess.get("precautions") or []:
        if isinstance(item, str) and item.strip():
            lines.append(item.strip())
    lines.append(f"来源邮件：{email.subject}")
    return (location[:200] if location else None), "\n".join(lines)[:1000]


async def ensure_email_schedules(
    session: AsyncSession,
    user: User,
    email: Email,
) -> int:
    """通用接口：按研判 JSON 为邮件创建日程（幂等）。

    自动待办、归档邮件恢复待处理都走这里；已存在同来源日程时直接跳过。
    """
    existing = await session.scalar(
        select(CalendarEvent.id)
        .where(CalendarEvent.source_email_id == email.id)
        .limit(1)
    )
    if existing is not None:
        return 0

    guess = (email.analysis_json or {}).get("guess") or {}
    base_title = (
        guess.get("schedule_summary")
        or guess.get("summary")
        or email.subject
        or "邮件日程"
    ).strip()[:40] or "邮件日程"
    location, details = _schedule_details(email)

    payloads: list[ScheduleCreate] = []
    for item in _analysis_times(email):
        if (item.get("confidence") or 0) < TODO_TIME_CONFIDENCE:
            continue
        start = _parse_schedule_time(item.get("start_date"), item.get("start_time"))
        if start is None:
            continue
        kind = _detect_kind(
            item.get("type"),
            f"{base_title} {item.get('raw') or ''}",
        )
        all_day = not item.get("start_time")
        end = start + (timedelta(days=1) if all_day else timedelta(minutes=30))
        payloads.append(
            ScheduleCreate(
                title=f"【{KIND_LABELS[kind]}】{base_title}"[:200],
                start=int(start.timestamp()),
                end=int(end.timestamp()),
                all_day=all_day,
                urgency="week",
                kind=kind,
                source="email",
                source_email_id=email.id,
                location=location,
                notes=details,
            )
        )
    if payloads:
        await schedule_service.create_schedules(session, user, payloads)
    return len(payloads)


async def apply_action(
    session: AsyncSession,
    user: User,
    email_id: str,
    action: str,
) -> ActionResult:
    """对邮件执行归档/待办/完成/删除/稍后/恢复操作。

    Args:
        session: 数据库会话。
        user: 当前用户。
        email_id: 邮件 ID。
        action: 见 EmailActionRequest；todo 会额外自动建日程。

    Returns:
        操作结果；todo 含是否建了日程、是否缺少日期。

    Raises:
        NotFoundError: 邮件不存在或不属于当前用户。
    """
    email = await session.scalar(
        select(Email)
        .join(Mailbox, Mailbox.id == Email.mailbox_id)
        .where(Email.id == email_id, Mailbox.user_id == user.id)
    )
    if email is None:
        raise NotFoundError("邮件不存在")

    if action == "todo":
        status = "pending"
    elif action == "snooze":
        status = "snoozed"
    elif action == "restore":
        status = "pending"
    else:
        status = ACTION_STATUS[action]

    email.status = status
    if status == "archived":
        _mark_archived(email)
        email.archive_reason_text = (
            "你标记了不感兴趣，已归档。"
            if action == "not_interested"
            else "你手动归档了这封邮件。"
        )
    else:
        _clear_archived(email)
        email.archive_reason_text = None
    if action == "not_interested":
        email.not_interested = True
    if action == "complete":
        email.completed_at = datetime.now(UTC)
    elif action in {"restore", "important"}:
        email.completed_at = None
        email.not_interested = False
    session.add(
        EmailAction(email_id=email.id, user_id=user.id, action=action)
    )
    await session.commit()

    if action == "complete":
        # 邮件完成 → 同一邮件产生的日程也完成。
        await session.execute(
            update(CalendarEvent)
            .where(CalendarEvent.source_email_id == email.id)
            .values(status="done", completed_at=datetime.now(UTC))
        )
        await session.commit()
        return ActionResult(status=status)

    if action in {"restore", "important"}:
        # 邮件回到待处理 → 关联日程恢复未完成，并在缺日程时补建。
        await session.execute(
            update(CalendarEvent)
            .where(CalendarEvent.source_email_id == email.id)
            .values(status="confirmed", completed_at=None)
        )
        await session.commit()
        created = await ensure_email_schedules(session, user, email)
        return ActionResult(
            status=status,
            schedule_created=created > 0,
            missing_time=not _has_analysis_time(email),
        )

    if action == "todo":
        created = await ensure_email_schedules(session, user, email)
        return ActionResult(
            status=status,
            schedule_created=created > 0,
            missing_time=not _has_analysis_time(email),
        )
    return ActionResult(status=status)


async def record_feedback(
    session: AsyncSession,
    user: User,
    email_id: str,
    feedback_type: str,
    note: str | None,
) -> str:
    """记录用户对研判结果的纠正，并按类型联动邮件状态。

    - `not_important`：归档；
    - `important`：移回待处理（救援）；
    - `wrong_time`：仅落库，不改状态。

    Returns:
        更新后的邮件状态。
    """
    email = await session.scalar(
        select(Email)
        .join(Mailbox, Mailbox.id == Email.mailbox_id)
        .where(Email.id == email_id, Mailbox.user_id == user.id)
    )
    if email is None:
        raise NotFoundError("邮件不存在")

    if feedback_type == "not_important":
        email.status = "archived"
        _mark_archived(email)
        email.archive_reason_text = "你反馈这封邮件不重要，已归档。"
    elif feedback_type == "important":
        email.status = "pending"
        _clear_archived(email)
        email.archive_reason_text = None

    session.add(
        EmailFeedback(
            email_id=email.id,
            user_id=user.id,
            feedback_type=feedback_type,
            note=note,
        )
    )
    await session.commit()
    # 反馈是强信号：隐式更新主题画像（不聊天询问）。
    if feedback_type in ("important", "not_important"):
        await profile_service.infer_implicit_profile(session, user)
    return email.status


DIGEST_LOOKBACK_DAYS = 30



async def list_archive_digests(
    session: AsyncSession,
    user: User,
    *,
    limit: int = 20,
) -> list:
    return await archive_digest_service.list_digests(
        session, user, limit=limit
    )


async def build_digest(
    session: AsyncSession,
    user: User,
    *,
    days: int = DIGEST_LOOKBACK_DAYS,
    digest_id: str | None = None,
) -> EmailDigestResponse:
    """返回最近一次或指定归档简报；不再按天重复总结旧归档邮件。"""
    digest = (
        await archive_digest_service.get_digest(session, user, digest_id)
        if digest_id
        else await archive_digest_service.latest_digest(session, user)
    )
    if digest is None:
        return EmailDigestResponse(
            summary=(
                "还没有归档简报。每天 12:00 和 20:00 会自动整理"
                "新增的归档邮件。"
            ),
            email_count=0,
            generated_at=datetime.now(UTC),
        )

    ids = [str(item) for item in (digest.email_ids or []) if item]
    rows = (
        await session.execute(
            select(Email, Mailbox.address, EmailAssessment)
            .join(Mailbox, Mailbox.id == Email.mailbox_id)
            .outerjoin(EmailAssessment, EmailAssessment.email_id == Email.id)
            .where(
                Mailbox.user_id == user.id,
                Email.id.in_(ids),
            )
        )
    ).all() if ids else []
    by_id = {email.id: (email, address, assessment) for email, address, assessment in rows}
    items: list[EmailListItem] = []
    for email_id in ids:
        row = by_id.get(email_id)
        if row is None:
            continue
        email, address, assessment = row
        items.append(
            _list_item(
                email,
                address,
                email.has_attachments,
                assessment.decision if assessment else None,
            )
        )
    return EmailDigestResponse(
        id=digest.id,
        title=digest.title,
        summary=digest.summary,
        email_count=digest.email_count,
        generated_at=digest.created_at,
        items=items,
    )
