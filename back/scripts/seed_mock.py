"""生成批量模拟数据，供管理后台联调与演示。

用法：
    python -m back.scripts.seed_mock --users 12 --reset
    python -m back.scripts.seed_mock --users 30 --seed 42

所有用户邮箱以 `mock` 开头；`--reset` 会先清理这些模拟用户及其全部关联数据。
数据由固定随机种子生成，同一参数可复现。
"""

from __future__ import annotations

import argparse
import asyncio
import hashlib
import random
import uuid
from datetime import date, datetime, timedelta, timezone
from typing import Any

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
    ProfileTopic,
    User,
    UserPersona,
    UserProfile,
)
from shared.db.session import create_engine, create_session_factory
from shared.db.url import database_url_from_env
from sqlalchemy import select

from back.scripts.seed_common import delete_user_data

CST = timezone(timedelta(hours=8))
REFERENCE_DAY = date(2026, 11, 12)

NAMES = (
    "李思远",
    "王雨桐",
    "张浩然",
    "刘欣怡",
    "陈子墨",
    "杨若曦",
    "赵一鸣",
    "黄诗涵",
    "周俊杰",
    "吴嘉怡",
    "徐文博",
    "孙梦琪",
    "马梓涵",
    "朱晨曦",
    "胡书瑶",
)

DOMAINS = ("school.edu", "gmail.com", "outlook.com", "qq.com", "163.com")

PROVIDER_BY_DOMAIN = {
    "school.edu": "other",
    "gmail.com": "gmail",
    "outlook.com": "outlook",
    "qq.com": "qq",
    "163.com": "163",
}

PERSONAS = (
    {
        "name": "学生",
        "subtitle": "本科在读",
        "description": "关注奖学金、教务通知与校园服务。",
        "topics": ["奖学金通知", "教务与选课", "校园服务"],
        "priority": "high",
        "topic_codes": ["scholarship", "campus"],
    },
    {
        "name": "求职者",
        "subtitle": "校招进行中",
        "description": "关注实习与校招流程、面试安排。",
        "topics": ["实习与校招", "面试安排"],
        "priority": "normal",
        "topic_codes": ["career"],
    },
    {
        "name": "开发者",
        "subtitle": "独立开发",
        "description": "关注云服务账单、产品订阅与开源项目。",
        "topics": ["云服务与账单", "开源项目"],
        "priority": "high",
        "topic_codes": ["billing", "custom"],
    },
    {
        "name": "研究生",
        "subtitle": "硕士在读",
        "description": "关注学术会议、论文截稿与导师通知。",
        "topics": ["学术会议", "论文投稿", "实验室动态"],
        "priority": "high",
        "topic_codes": ["academic", "lab"],
    },
    {
        "name": "实习生",
        "subtitle": "算法组实习",
        "description": "关注实习周报、例会与任务分派。",
        "topics": ["实习工作", "团队例会"],
        "priority": "normal",
        "topic_codes": ["career", "lab"],
    },
    {
        "name": "创作者",
        "subtitle": "内容创作",
        "description": "关注合作邀约、平台通知与生活兴趣。",
        "topics": ["合作邀约", "平台通知"],
        "priority": "normal",
        "topic_codes": ["life", "custom"],
    },
)

IDENTITY_BY_PERSONA = {
    "学生": ("student", "undergrad"),
    "研究生": ("student", "master"),
    "求职者": ("other", None),
    "开发者": ("founder", None),
    "实习生": ("employed", None),
    "创作者": ("creator", None),
}

TEMPLATES: tuple[dict[str, Any], ...] = (
    {
        "key": "scholarship",
        "subject": "2026 年秋季奖学金评定材料开始收取",
        "sender_name": "学工办",
        "sender_local": "student-affairs",
        "sender_domain": "school.edu",
        "topic": "scholarship",
        "topic_label": "奖学金通知",
        "importance": "important",
        "score": 86,
        "confidence": 0.9,
        "decision": "push",
        "summary": "奖学金材料开始收取，需在截止前提交成绩单与申请表。",
        "why": "命中奖学金主题，且包含明确截止时间与待办。",
        "body": (
            "2026 年秋季奖学金评定材料现已开始收取，请于 11 月 20 日 18:00 前提交成绩单与申请表。"
        ),
        "extracted": {
            "deadline": "2026-11-20T18:00:00+08:00",
            "action_items": ["提交成绩单", "提交申请表"],
        },
        "event": {
            "title": "奖学金材料提交截止",
            "start": "2026-11-20T18:00:00+08:00",
            "end": "2026-11-20T18:30:00+08:00",
            "location": "学工系统线上提交",
        },
        "attachment": ("奖学金申请表.txt", "text/plain", "奖学金申请表\n姓名：\n学号：\n"),
    },
    {
        "key": "interview",
        "subject": "简历初筛通过：线上初面安排",
        "sender_name": "校园招聘",
        "sender_local": "campus",
        "sender_domain": "bytedance.com",
        "topic": "career",
        "topic_label": "实习与校招",
        "importance": "important",
        "score": 78,
        "confidence": 0.86,
        "decision": "push",
        "summary": "简历初筛通过，邀请参加 11 月 18 日 14:00 线上初面。",
        "why": "命中实习与校招主题，包含明确面试时间。",
        "body": "恭喜通过简历初筛，邀请你参加 11 月 18 日 14:00 的线上初面，会议链接见附件。",
        "extracted": {
            "event": {
                "title": "线上初面",
                "start": "2026-11-18T14:00:00+08:00",
                "end": "2026-11-18T15:00:00+08:00",
                "location": "飞书视频会议",
            }
        },
        "event": {
            "title": "线上初面",
            "start": "2026-11-18T14:00:00+08:00",
            "end": "2026-11-18T15:00:00+08:00",
            "location": "飞书视频会议",
        },
        "attachment": ("面试邀请.ics", "text/calendar", "BEGIN:VCALENDAR\nEND:VCALENDAR\n"),
    },
    {
        "key": "bill",
        "subject": "11 月云服务账单已出",
        "sender_name": "阿里云",
        "sender_local": "billing",
        "sender_domain": "aliyun.com",
        "topic": "billing",
        "topic_label": "账单与续费",
        "importance": "important",
        "score": 72,
        "confidence": 0.84,
        "decision": "push",
        "summary": "本月云服务账单 219.12 元，需核对资源用量。",
        "why": "命中账单与续费主题，涉及金额。",
        "body": "您 11 月的云服务账单为 219.12 元，其中 ECS 186.00 元、OSS 6.24 元、CDN 26.88 元。",
        "extracted": {
            "amount": 219.12,
            "action_items": ["核对 ECS 用量", "确认 CDN 流量"],
        },
    },
    {
        "key": "meeting",
        "subject": "明天下午临时组会",
        "sender_name": "王导师",
        "sender_local": "advisor",
        "sender_domain": "school.edu",
        "topic": "lab",
        "topic_label": "实验室动态",
        "importance": "normal",
        "score": 42,
        "confidence": 0.55,
        "decision": "archive",
        "summary": "导师通知明天下午临时组会。",
        "why": "未给出具体日期，置信度偏低，先归档观察。",
        "body": "明天下午 3 点在实验室开个短会，同步课题进展，大概一小时。",
        "extracted": {
            "event": {
                "title": "临时组会",
                "start": "2026-11-13T15:00:00+08:00",
                "end": "2026-11-13T16:00:00+08:00",
                "location": "实验室",
            }
        },
        "event": {
            "title": "临时组会",
            "start": "2026-11-13T15:00:00+08:00",
            "end": "2026-11-13T16:00:00+08:00",
            "location": "实验室",
        },
    },
    {
        "key": "newsletter",
        "subject": "本周产品观察：AI 邮件助手动态",
        "sender_name": "Product Weekly",
        "sender_local": "newsletter",
        "sender_domain": "productweekly.io",
        "topic": "life",
        "topic_label": "生活与兴趣",
        "importance": "low",
        "score": 18,
        "confidence": 0.95,
        "decision": "archive",
        "summary": "产品行业周报，与当前关注主题无直接关系。",
        "why": "订阅类内容，未命中角色画像。",
        "body": "本周关注 AI 邮件助手的分类准确率、用户留存与隐私策略。",
    },
    {
        "key": "campus",
        "subject": "教务系统选课提醒",
        "sender_name": "教务处",
        "sender_local": "registrar",
        "sender_domain": "school.edu",
        "topic": "campus",
        "topic_label": "校园通知",
        "importance": "normal",
        "score": 55,
        "confidence": 0.66,
        "decision": "digest",
        "summary": "下学期选课将于 11 月 15 日开放，需要提前确认培养方案。",
        "why": "命中校园通知主题，截止时间不紧急，放入摘要。",
        "body": "下学期选课将于 11 月 15 日 10:00 开放，请提前确认培养方案与学分要求。",
        "extracted": {
            "deadline": "2026-11-15T10:00:00+08:00",
            "action_items": ["确认培养方案"],
        },
    },
    {
        "key": "security",
        "subject": "新设备登录提醒",
        "sender_name": "账号安全",
        "sender_local": "security",
        "sender_domain": "mailcue.app",
        "topic": "security",
        "topic_label": "账号与安全",
        "importance": "important",
        "score": 90,
        "confidence": 0.96,
        "decision": "push",
        "summary": "检测到新设备登录，如非本人操作请立即修改密码。",
        "why": "安全类邮件强制保护，优先推送。",
        "body": "检测到一台新设备登录你的账号。如非本人操作，请立即修改密码并退出其他设备。",
        "extracted": {"action_items": ["确认登录设备", "必要时修改密码"]},
    },
    {
        "key": "cfp",
        "subject": "CVPR 2027 Workshop 征稿通知",
        "sender_name": "CVPR Workshop 组委会",
        "sender_local": "cfp",
        "sender_domain": "cvpr-workshop.org",
        "topic": "academic",
        "topic_label": "论文与会议",
        "importance": "important",
        "score": 74,
        "confidence": 0.81,
        "decision": "push",
        "summary": "Workshop 开放征稿，12 月 15 日 23:59 AoE 截稿。",
        "why": "命中论文与会议主题，包含明确截稿时间。",
        "body": (
            "CVPR 2027 Workshop on Efficient Vision 现开放征稿，截稿日期 12 月 15 日 23:59 AoE。"
        ),
        "extracted": {
            "deadline": "2026-12-15T23:59:00-12:00",
            "action_items": ["确定投稿题目", "准备 4–8 页稿件"],
        },
        "event": {
            "title": "CVPR Workshop 截稿",
            "start": "2026-12-16T07:59:00+08:00",
            "end": "2026-12-16T08:29:00+08:00",
            "location": "线上投稿系统",
        },
    },
    {
        "key": "pr",
        "subject": "[mailcue-kit] PR #128 请求评审",
        "sender_name": "GitHub",
        "sender_local": "notifications",
        "sender_domain": "github.com",
        "topic": "custom",
        "topic_label": "PR 与 Issue",
        "importance": "important",
        "score": 69,
        "confidence": 0.78,
        "decision": "push",
        "summary": "PR #128 请求评审，CI 已通过。",
        "why": "命中开源维护者角色，且你是合并前置的 CODEOWNER。",
        "body": "chen-mo 请求你评审 PR #128「feat: batch archive API」，CI 已通过。",
        "extracted": {"action_items": ["评审 PR #128"]},
    },
    {
        "key": "delivery",
        "subject": "快递已到达菜鸟驿站",
        "sender_name": "菜鸟驿站",
        "sender_local": "notice",
        "sender_domain": "cainiao.com",
        "topic": "life",
        "topic_label": "生活与兴趣",
        "importance": "low",
        "score": 25,
        "confidence": 0.9,
        "decision": "archive",
        "summary": "快递已到驿站，凭取件码取件。",
        "why": "生活通知，无需及时处理。",
        "body": "你的快递已到达菜鸟驿站，取件码 8-2-1024，请及时领取。",
    },
)


def _uid(*parts: str) -> str:
    """生成稳定的 UUID，便于重复执行时定位数据。"""
    return str(uuid.uuid5(uuid.NAMESPACE_URL, "mailcue-mock/" + "/".join(parts)))


def _dt(day: int, hour: int, minute: int) -> datetime:
    """构造 2026 年 11 月的东八区时间。"""
    return datetime(2026, 11, day, hour, minute, tzinfo=CST)


def _html(salutation: str, body: str, extra: str = "") -> str:
    """生成模拟邮件的 HTML 正文。"""
    return (
        "<div style=\"font-family:-apple-system,'PingFang SC',sans-serif;"
        'color:#1d1d1f;line-height:1.65;font-size:14px;">'
        f'<p style="margin:0 0 12px;">{salutation} 你好：</p>'
        f'<p style="margin:0 0 12px;">{body}</p>'
        f"{extra}"
        '<p style="margin:0;color:#6e6e73;font-size:12px;">'
        "此邮件由模拟数据生成器创建。</p></div>"
    )


def _extra_html(template: dict[str, Any]) -> str:
    """把提取字段渲染成邮件里的信息块。"""
    extracted = template.get("extracted") or {}
    rows = []
    if extracted.get("deadline"):
        rows.append(f"<strong>截止时间</strong>：{extracted['deadline']}")
    if extracted.get("amount"):
        rows.append(f"<strong>金额</strong>：¥{extracted['amount']}")
    if extracted.get("action_items"):
        rows.append("<strong>待办</strong>：" + "、".join(extracted["action_items"]))
    if not rows:
        return ""
    return (
        '<div style="padding:12px;border-radius:10px;background:#f5f5f7;margin:12px 0;">'
        + "<br>".join(rows)
        + "</div>"
    )


def _steps(
    template: dict[str, Any],
    persona_name: str,
    score: int,
) -> list[dict[str, object]]:
    """生成五步推理流程。"""
    extracted = template.get("extracted") or {}
    signal_parts = []
    if extracted.get("deadline"):
        signal_parts.append("截止时间")
    if extracted.get("amount"):
        signal_parts.append("金额")
    if extracted.get("action_items"):
        signal_parts.append(f"待办 {len(extracted['action_items'])} 项")
    signals = "、".join(signal_parts) or "无硬信号"

    return [
        {
            "key": "parse",
            "title": "解析邮件",
            "detail": "已解析发件人、收件人、正文与附件。",
            "status": "done",
        },
        {
            "key": "signals",
            "title": "提取关键信号",
            "detail": signals,
            "status": "done",
        },
        {
            "key": "persona",
            "title": "匹配角色画像",
            "detail": f"命中「{persona_name}」画像：{template['topic_label']}。",
            "weight": 35,
            "status": "match",
        },
        {
            "key": "score",
            "title": "计算重要性",
            "detail": f"主题权重、硬信号与历史行为合计 {score} 分。",
            "status": "done",
        },
        {
            "key": "decision",
            "title": "生成分流结论",
            "detail": f"{score} 分，判定为{template['decision']}。",
            "status": template["decision"],
        },
    ]


def _urgency(start: datetime) -> str:
    """按参考日期计算日程紧急度。"""
    day = start.date()
    if day <= REFERENCE_DAY:
        return "urgent"
    if day <= REFERENCE_DAY + timedelta(days=2):
        return "today"
    if day <= REFERENCE_DAY + timedelta(days=7):
        return "this_week"
    return "later"


async def seed(users_count: int, reset: bool, seed_value: int) -> None:
    """生成模拟用户及其全部关联数据。"""
    rng = random.Random(seed_value)
    database_url = database_url_from_env()
    engine = create_engine(database_url)
    session_factory = create_session_factory(engine)

    try:
        async with session_factory() as session:
            if reset:
                existing = (
                    await session.execute(select(User.id).where(User.login_email.like("mock%@%")))
                ).scalars()
                existing_ids = tuple(existing.all())
                if existing_ids:
                    await delete_user_data(session, existing_ids)

            if not reset:
                existing_user = await session.scalar(
                    select(User.id).where(User.login_email.like("mock%@%"))
                )
                if existing_user is not None:
                    print("mock data already exists; skip (use --reset to rebuild)")
                    return

            counts = {
                "users": 0,
                "profiles": 0,
                "personas": 0,
                "mailboxes": 0,
                "emails": 0,
                "attachments": 0,
                "assessments": 0,
                "calendar_events": 0,
                "digests": 0,
                "notifications": 0,
                "devices": 0,
                "sessions": 0,
                "consents": 0,
                "audit_logs": 0,
            }

            for index in range(users_count):
                name = NAMES[index % len(NAMES)]
                local = f"mock{index + 1:02d}"
                domain = DOMAINS[index % len(DOMAINS)]
                login_email = f"{local}@{domain}"
                user_id = _uid("user", local)
                created_at = _dt(1, 9, 0)
                personas = rng.sample(PERSONAS, k=1 if index % 3 else 2)
                primary_persona = personas[0]

                session.add(
                    User(
                        id=user_id,
                        login_email=login_email,
                        display_name=name,
                        status="active",
                        locale="zh-CN",
                        timezone="Asia/Shanghai",
                        onboarding_state="profile_done",
                        created_at=created_at,
                        last_login_at=_dt(12, rng.randint(8, 22), rng.randint(0, 59)),
                    )
                )
                counts["users"] += 1

                identity_type, stage = IDENTITY_BY_PERSONA[primary_persona["name"]]
                session.add(
                    UserProfile(
                        user_id=user_id,
                        identity_type=identity_type,
                        stage=stage,
                        major=rng.choice(["信息管理", "计算机科学", "经济学", "设计", "电子工程"]),
                        research_directions=rng.sample(
                            ["信息检索", "数据分析", "人机交互", "机器学习"],
                            k=2,
                        ),
                        work_content=f"正在使用 MailKit 管理 {len(personas)} 个场景的邮件。",
                        interests=rng.sample(
                            ["摄影", "骑行", "跑步", "播客", "咖啡"],
                            k=2,
                        ),
                        rhythms=rng.sample(["morning", "evening", "weekend"], k=2),
                        reminder_intensity=rng.choice(["important_instant", "daily_digest"]),
                        status="active",
                        source="onboarding",
                        version=rng.randint(1, 3),
                        created_at=created_at,
                        updated_at=_dt(10, 10, 0),
                    )
                )
                counts["profiles"] += 1

                topic_codes = {
                    "security",
                    *primary_persona["topic_codes"],
                }
                if len(personas) > 1:
                    topic_codes.update(personas[1]["topic_codes"])
                for code in sorted(topic_codes):
                    session.add(
                        ProfileTopic(
                            id=_uid("profile-topic", user_id, code),
                            user_id=user_id,
                            topic_code=code,
                            weight=rng.randint(4, 10),
                            muted=code == "life" and rng.random() < 0.3,
                            source="onboarding",
                            created_at=created_at,
                        )
                    )

                for position, persona in enumerate(personas):
                    session.add(
                        UserPersona(
                            id=_uid("persona", user_id, str(position)),
                            user_id=user_id,
                            name=persona["name"],
                            subtitle=persona["subtitle"],
                            description=persona["description"],
                            topics=persona["topics"],
                            priority=persona["priority"],
                            is_active=True,
                            created_at=created_at,
                        )
                    )
                    counts["personas"] += 1

                provider = PROVIDER_BY_DOMAIN[domain]
                mailbox_ids = [
                    _uid("mailbox", user_id, "primary"),
                ]
                session.add(
                    Mailbox(
                        id=mailbox_ids[0],
                        user_id=user_id,
                        provider=provider,
                        address=login_email,
                        display_name=name,
                        auth_type="oauth" if provider in {"gmail", "outlook"} else "imap",
                        status="active",
                        is_default=True,
                        sync_cursor="UID=1024",
                        last_sync_at=_dt(12, 11, 30),
                        created_at=created_at,
                    )
                )
                counts["mailboxes"] += 1
                if index % 2 == 0:
                    work_address = f"{local}.work@gmail.com"
                    mailbox_ids.append(_uid("mailbox", user_id, "work"))
                    session.add(
                        Mailbox(
                            id=mailbox_ids[1],
                            user_id=user_id,
                            provider="gmail",
                            address=work_address,
                            display_name=f"{name} · 工作",
                            auth_type="oauth",
                            status="active",
                            is_default=False,
                            sync_cursor="UID=512",
                            last_sync_at=_dt(12, 10, 20),
                            created_at=created_at,
                        )
                    )
                    counts["mailboxes"] += 1

                templates = rng.sample(TEMPLATES, k=rng.randint(4, 6))
                for email_index, template in enumerate(templates):
                    email_id = _uid("email", user_id, str(email_index))
                    mailbox_id = rng.choice(mailbox_ids)
                    day = rng.randint(1, 12)
                    received_at = _dt(day, rng.randint(7, 21), rng.randint(0, 59))
                    selected_persona = rng.choice(personas)
                    session.add(
                        Email(
                            id=email_id,
                            mailbox_id=mailbox_id,
                            provider_message_id=_uid("message", user_id, str(email_index)),
                            subject=template["subject"],
                            sender_name=template["sender_name"],
                            sender_address=(
                                f"{template['sender_local']}@{template['sender_domain']}"
                            ),
                            recipients=[login_email],
                            snippet=template["body"][:120],
                            received_at=received_at,
                            status=("archived" if template["decision"] == "archive" else "pending"),
                            has_attachments=bool(template.get("attachment")),
                            body_text=template["body"],
                            body_html=_html(
                                name,
                                template["body"],
                                _extra_html(template),
                            ),
                            fingerprint=_uid("fingerprint", user_id, str(email_index)),
                            created_at=received_at,
                        )
                    )
                    counts["emails"] += 1

                    attachment = template.get("attachment")
                    if attachment:
                        filename, content_type, text = attachment
                        content = text.encode("utf-8") if isinstance(text, str) else text
                        session.add(
                            EmailAttachment(
                                id=_uid("attachment", user_id, str(email_index)),
                                email_id=email_id,
                                filename=filename,
                                content_type=content_type,
                                size_bytes=len(content),
                                content=content,
                            )
                        )
                        counts["attachments"] += 1

                    score = max(
                        0,
                        min(100, template["score"] + rng.randint(-6, 6)),
                    )
                    confidence = round(
                        max(
                            0.3,
                            min(
                                0.99,
                                template["confidence"] + rng.uniform(-0.05, 0.05),
                            ),
                        ),
                        2,
                    )
                    assessment_id = _uid("assessment", user_id, str(email_index))
                    extracted = template.get("extracted")
                    reasons = [
                        {
                            "type": "topic_match",
                            "code": template["topic"],
                            "label": template["topic_label"],
                            "weight": 35,
                        }
                    ]
                    if extracted and extracted.get("deadline"):
                        reasons.append({"type": "deadline", "label": "明确截止时间", "weight": 25})
                    if extracted and extracted.get("amount"):
                        reasons.append({"type": "amount", "label": "涉及金额", "weight": 15})

                    session.add(
                        EmailAssessment(
                            id=assessment_id,
                            email_id=email_id,
                            importance=template["importance"],
                            score=score,
                            confidence=confidence,
                            decision=template["decision"],
                            summary=template["summary"],
                            why_text=template["why"],
                            reasons=reasons,
                            topics=[template["topic"]],
                            extracted=extracted,
                            reasoning_steps=_steps(
                                template,
                                selected_persona["name"],
                                score,
                            ),
                            model_version="mailcue-triage-1.2",
                            prompt_version="triage-prompt-1.4",
                            latency_ms=rng.randint(420, 2400),
                            status="success",
                            assessed_at=received_at + timedelta(minutes=1),
                        )
                    )
                    counts["assessments"] += 1
                    session.add(
                        AssessmentTopic(
                            id=_uid("assessment-topic", assessment_id),
                            assessment_id=assessment_id,
                            topic_code=template["topic"],
                            weight=35,
                        )
                    )

                    event_template = template.get("event")
                    if event_template and template["decision"] != "archive":
                        start = datetime.fromisoformat(event_template["start"])
                        end = datetime.fromisoformat(event_template["end"])
                        event_id = _uid("event", user_id, str(email_index))
                        event = CalendarEvent(
                            id=event_id,
                            user_id=user_id,
                            title=event_template["title"],
                            start_at=start,
                            end_at=end,
                            all_day=False,
                            location=event_template.get("location"),
                            notes=f"来自邮件：{template['subject']}",
                            source="email",
                            source_email_id=email_id,
                            status="confirmed",
                            urgency=_urgency(start),
                            reminders=[1440, 60],
                            calendar_target=["apple_calendar", "mailcue_only"],
                            created_at=received_at,
                        )
                        session.add(event)
                        counts["calendar_events"] += 1

                        if rng.random() < 0.6:
                            session.add(
                                EmailAction(
                                    id=_uid("action", user_id, str(email_index)),
                                    email_id=email_id,
                                    user_id=user_id,
                                    action="calendar_add",
                                    calendar_event_id=event_id,
                                    created_at=received_at + timedelta(minutes=5),
                                )
                            )

                    if template["decision"] == "push":
                        session.add(
                            Notification(
                                id=_uid("notification", user_id, str(email_index)),
                                user_id=user_id,
                                type="important_email",
                                title=f"{template['sender_name']}：{template['subject']}",
                                body=template["summary"],
                                deeplink=f"/emails/{email_id}",
                                email_id=email_id,
                                scheduled_at=received_at + timedelta(minutes=1),
                                sent_at=received_at + timedelta(minutes=1),
                                status="sent",
                                created_at=received_at + timedelta(minutes=1),
                            )
                        )
                        counts["notifications"] += 1

                    if template["decision"] == "archive" and rng.random() < 0.25:
                        session.add(
                            EmailFeedback(
                                id=_uid("feedback", user_id, str(email_index)),
                                email_id=email_id,
                                user_id=user_id,
                                feedback_type="rescue",
                                note="用户认为这封邮件不应归档。",
                                created_at=received_at + timedelta(hours=2),
                            )
                        )

                for offset in range(5):
                    digest_date = REFERENCE_DAY - timedelta(days=offset)
                    total = rng.randint(2, 9)
                    pending = rng.randint(0, total)
                    archived = rng.randint(0, total - pending)
                    session.add(
                        DailyDigest(
                            id=_uid("digest", user_id, digest_date.isoformat()),
                            user_id=user_id,
                            date=digest_date,
                            total_count=total,
                            pending_count=pending,
                            archived_count=archived,
                            event_count=rng.randint(0, 2),
                            generated_at=datetime.combine(
                                digest_date,
                                datetime.min.time(),
                                tzinfo=CST,
                            )
                            + timedelta(hours=8),
                            read_at=(
                                datetime.combine(
                                    digest_date,
                                    datetime.min.time(),
                                    tzinfo=CST,
                                )
                                + timedelta(hours=8, minutes=20)
                                if rng.random() < 0.6
                                else None
                            ),
                        )
                    )
                    counts["digests"] += 1

                if index % 2 == 0:
                    device_id = _uid("device", user_id)
                    session.add(
                        Device(
                            id=device_id,
                            user_id=user_id,
                            platform="ios",
                            push_token=_uid("push", user_id),
                            app_version=f"1.0.{index % 5}",
                            timezone="Asia/Shanghai",
                            last_active_at=_dt(12, rng.randint(8, 22), 0),
                            created_at=created_at,
                        )
                    )
                    counts["devices"] += 1
                    session.add(
                        AuthSession(
                            id=_uid("session", user_id),
                            user_id=user_id,
                            device_id=device_id,
                            refresh_token_hash=hashlib.sha256(
                                f"mock-refresh-{user_id}".encode()
                            ).hexdigest(),
                            status="active",
                            expires_at=_dt(30, 23, 59),
                            last_used_at=_dt(12, 12, 0),
                            created_at=_dt(2, 9, 0),
                        )
                    )
                    counts["sessions"] += 1

                for consent_type in ("terms", "privacy", "email_processing"):
                    session.add(
                        ConsentRecord(
                            id=_uid("consent", user_id, consent_type),
                            user_id=user_id,
                            consent_type=consent_type,
                            version="1.0",
                            granted_at=created_at,
                            ip_hash=hashlib.sha256(user_id.encode()).hexdigest()[:32],
                        )
                    )
                    counts["consents"] += 1

                for audit_index, event in enumerate(("login", "mailbox_bind", "token_refresh")):
                    session.add(
                        AuditLog(
                            id=_uid("audit", user_id, str(audit_index)),
                            user_id=user_id,
                            event=event,
                            target=login_email if event == "mailbox_bind" else "ios",
                            result="success",
                            ip_hash=hashlib.sha256(user_id.encode()).hexdigest()[:32],
                            created_at=_dt(12, 8 + audit_index, 10),
                        )
                    )
                    counts["audit_logs"] += 1

            await session.commit()

            print(
                "seeded mock data: " + " ".join(f"{key}={value}" for key, value in counts.items())
            )
    finally:
        await engine.dispose()


def main() -> None:
    """命令行入口。"""
    parser = argparse.ArgumentParser(description="生成 MailKit 管理后台模拟数据")
    parser.add_argument("--users", type=int, default=12, help="生成用户数，默认 12")
    parser.add_argument("--seed", type=int, default=20261112, help="随机种子")
    parser.add_argument(
        "--reset",
        action="store_true",
        help="先清理 login_email 以 mock 开头的用户及其关联数据",
    )
    args = parser.parse_args()
    if args.users < 1:
        parser.error("--users 必须大于 0")
    asyncio.run(seed(args.users, args.reset, args.seed))


if __name__ == "__main__":
    main()
