"""插入管理后台演示数据；支持重置后重新写入。

用法：
    DATABASE_URL=postgresql+asyncpg://... python -m back.scripts.seed_demo
    DATABASE_URL=postgresql+asyncpg://... python -m back.scripts.seed_demo --reset

演示数据全部为虚构内容，仅用于检查后台的邮件、画像与推理展示。
"""

from __future__ import annotations

import argparse
import asyncio
import hashlib
import struct
import zlib
from datetime import date, datetime, timedelta, timezone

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
    ProfileChange,
    ProfileTopic,
    User,
    UserPersona,
    UserProfile,
)
from shared.db.session import create_engine, create_session_factory
from shared.db.url import database_url_from_env

from back.scripts.seed_common import delete_user_data

CST = timezone(timedelta(hours=8))

USER_IDS = (
    "00000000-0000-0000-0000-000000000001",
    "00000000-0000-0000-0000-000000000002",
    "00000000-0000-0000-0000-000000000003",
)

PERSONA_STUDENT = "00000000-0000-0000-0000-000000000101"
PERSONA_JOB = "00000000-0000-0000-0000-000000000102"
PERSONA_DEV = "00000000-0000-0000-0000-000000000201"
PERSONA_OSS = "00000000-0000-0000-0000-000000000202"
PERSONA_GRAD = "00000000-0000-0000-0000-000000000301"
PERSONA_INTERN = "00000000-0000-0000-0000-000000000302"

MAILBOX_SCHOOL = "00000000-0000-0000-0000-000000000401"
MAILBOX_WORK = "00000000-0000-0000-0000-000000000402"
MAILBOX_DEV = "00000000-0000-0000-0000-000000000403"
MAILBOX_OUTLOOK = "00000000-0000-0000-0000-000000000404"
MAILBOX_GRAD = "00000000-0000-0000-0000-000000000405"

EMAIL_SCHOLARSHIP = "00000000-0000-0000-0000-000000000501"
EMAIL_INTERVIEW = "00000000-0000-0000-0000-000000000502"
EMAIL_GITHUB = "00000000-0000-0000-0000-000000000503"
EMAIL_MEAL = "00000000-0000-0000-0000-000000000504"
EMAIL_MEETING = "00000000-0000-0000-0000-000000000505"
EMAIL_CLOUD_BILL = "00000000-0000-0000-0000-000000000506"
EMAIL_PR_REVIEW = "00000000-0000-0000-0000-000000000507"
EMAIL_WEEKLY = "00000000-0000-0000-0000-000000000508"
EMAIL_CFP = "00000000-0000-0000-0000-000000000509"
EMAIL_NEWSLETTER = "00000000-0000-0000-0000-000000000510"


def _dt(day: int, hour: int, minute: int) -> datetime:
    """构造 2026 年 11 月的演示时间（东八区）。"""
    return datetime(2026, 11, day, hour, minute, tzinfo=CST)


def _png(width: int, height: int, start: tuple[int, int, int], end: tuple[int, int, int]) -> bytes:
    """生成一张渐变 PNG，用作演示附件图片。"""
    raw = bytearray()
    for _ in range(height):
        raw.append(0)  # 每行的 PNG 过滤类型
        for x in range(width):
            ratio = x / max(1, width - 1)
            raw.append(int(start[0] * (1 - ratio) + end[0] * ratio))
            raw.append(int(start[1] * (1 - ratio) + end[1] * ratio))
            raw.append(int(start[2] * (1 - ratio) + end[2] * ratio))

    def chunk(tag: bytes, data: bytes) -> bytes:
        """构造一个 PNG 数据块。"""
        return (
            struct.pack(">I", len(data))
            + tag
            + data
            + struct.pack(">I", zlib.crc32(tag + data) & 0xFFFFFFFF)
        )

    header = struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0)
    return (
        b"\x89PNG\r\n\x1a\n"
        + chunk(b"IHDR", header)
        + chunk(b"IDAT", zlib.compress(bytes(raw), 9))
        + chunk(b"IEND", b"")
    )


def _html(inner: str) -> str:
    """给邮件正文包一层基础字体与颜色。"""
    return (
        "<div style=\"font-family:-apple-system,'PingFang SC',sans-serif;"
        'color:#1d1d1f;line-height:1.65;font-size:14px;">' + inner + "</div>"
    )


def _reasoning(
    *,
    parsed: str,
    signals: str,
    persona: str,
    persona_detail: str,
    weight: int,
    score_detail: str,
    decision_detail: str,
    decision_status: str,
) -> list[dict[str, object]]:
    """生成五步推理流程，供后台时间线展示。"""
    return [
        {
            "key": "parse",
            "title": "解析邮件",
            "detail": parsed,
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
            "detail": persona_detail,
            "weight": weight,
            "status": "match",
        },
        {
            "key": "score",
            "title": "计算重要性",
            "detail": score_detail,
            "status": "done",
        },
        {
            "key": "decision",
            "title": "生成分流结论",
            "detail": decision_detail,
            "status": decision_status,
        },
    ]


async def _reset_demo(session) -> None:
    """删除既有演示数据，避免重复插入。"""
    await delete_user_data(session, USER_IDS)


def _seed_product_entities(session, assessments: list[EmailAssessment]) -> None:
    """写入画像、主题关联、日程、通知、设备、同意与审计演示数据。"""
    session.add_all(
        [
            UserProfile(
                user_id=USER_IDS[0],
                identity_type="student",
                stage="undergrad",
                major="信息管理",
                research_directions=["信息检索", "数据分析"],
                work_content="准备校招与奖学金申请",
                interests=["摄影", "骑行"],
                rhythms=["morning", "weekend"],
                reminder_intensity="important_instant",
                status="active",
                source="onboarding",
                version=2,
            ),
            UserProfile(
                user_id=USER_IDS[1],
                identity_type="founder",
                work_content="维护 mailcue-kit 与独立产品",
                research_directions=[],
                interests=["开源", "跑步"],
                rhythms=["evening"],
                reminder_intensity="daily_digest",
                status="active",
                source="onboarding",
                version=1,
            ),
            UserProfile(
                user_id=USER_IDS[2],
                identity_type="student",
                stage="master",
                major="计算机视觉",
                research_directions=["高效推理", "模型压缩"],
                work_content="准备 CVPR Workshop 投稿",
                interests=["论文", "咖啡"],
                rhythms=["evening", "weekend"],
                reminder_intensity="important_instant",
                status="active",
                source="onboarding",
                version=2,
            ),
        ]
    )

    profile_topics = [
        ("b001", USER_IDS[0], "scholarship", 9),
        ("b002", USER_IDS[0], "career", 8),
        ("b003", USER_IDS[0], "campus", 6),
        ("b004", USER_IDS[0], "lab", 5),
        ("b005", USER_IDS[0], "security", 10),
        ("b006", USER_IDS[1], "billing", 8),
        ("b007", USER_IDS[1], "career", 4),
        ("b008", USER_IDS[1], "security", 10),
        ("b009", USER_IDS[1], "life", 5),
        ("b010", USER_IDS[2], "academic", 9),
        ("b011", USER_IDS[2], "lab", 7),
        ("b012", USER_IDS[2], "security", 10),
        ("b013", USER_IDS[2], "campus", 5),
    ]
    session.add_all(
        [
            ProfileTopic(
                id=f"00000000-0000-0000-0000-00000000{suffix}",
                user_id=user_id,
                topic_code=code,
                weight=weight,
                muted=False,
                source="onboarding",
            )
            for suffix, user_id, code, weight in profile_topics
        ]
    )

    session.add_all(
        [
            CalendarEvent(
                id="00000000-0000-0000-0000-00000000c001",
                user_id=USER_IDS[0],
                title="奖学金材料提交截止",
                start_at=_dt(20, 18, 0),
                end_at=_dt(20, 18, 30),
                all_day=False,
                location="学工系统线上提交",
                notes="来自邮件：2026 年秋季奖学金评定材料",
                source="email",
                source_email_id=EMAIL_SCHOLARSHIP,
                status="confirmed",
                urgency="this_week",
                reminders=[1440, 60],
                calendar_target=["apple_calendar", "mailcue_only"],
            ),
            CalendarEvent(
                id="00000000-0000-0000-0000-00000000c002",
                user_id=USER_IDS[0],
                title="字节跳动线上初面",
                start_at=_dt(18, 14, 0),
                end_at=_dt(18, 15, 0),
                all_day=False,
                location="飞书视频会议",
                notes="来自邮件：简历初筛通过",
                source="email",
                source_email_id=EMAIL_INTERVIEW,
                status="confirmed",
                urgency="this_week",
                reminders=[1440, 60],
                calendar_target=["apple_calendar"],
            ),
            CalendarEvent(
                id="00000000-0000-0000-0000-00000000c003",
                user_id=USER_IDS[0],
                title="导师临时组会",
                start_at=_dt(11, 15, 0),
                end_at=_dt(11, 16, 0),
                all_day=False,
                location="实验室",
                source="email",
                source_email_id=EMAIL_MEETING,
                status="done",
                urgency="today",
                reminders=[60],
                calendar_target=["mailcue_only"],
                completed_at=_dt(11, 16, 5),
            ),
            CalendarEvent(
                id="00000000-0000-0000-0000-00000000c004",
                user_id=USER_IDS[2],
                title="CVPR 2027 Workshop 截稿",
                start_at=_dt(16, 7, 59),
                end_at=_dt(16, 8, 29),
                all_day=False,
                location="线上投稿系统",
                source="email",
                source_email_id=EMAIL_CFP,
                status="confirmed",
                urgency="later",
                reminders=[1440, 60],
                calendar_target=["apple_calendar", "mailcue_only"],
            ),
        ]
    )

    session.add_all(
        [
            DailyDigest(
                id="00000000-0000-0000-0000-00000000d001",
                user_id=USER_IDS[0],
                date=date(2026, 11, 12),
                total_count=4,
                pending_count=2,
                archived_count=2,
                event_count=0,
                generated_at=_dt(12, 8, 0),
                read_at=_dt(12, 8, 25),
            ),
            DailyDigest(
                id="00000000-0000-0000-0000-00000000d002",
                user_id=USER_IDS[2],
                date=date(2026, 11, 11),
                total_count=2,
                pending_count=2,
                archived_count=0,
                event_count=1,
                generated_at=_dt(11, 8, 0),
            ),
        ]
    )

    session.add_all(
        [
            Notification(
                id="00000000-0000-0000-0000-00000000e001",
                user_id=USER_IDS[0],
                type="important_email",
                title="学工办 · 张老师：奖学金评定材料开始收取",
                body="11 月 20 日 18:00 前提交成绩单与申请表",
                deeplink="/emails/" + EMAIL_SCHOLARSHIP,
                email_id=EMAIL_SCHOLARSHIP,
                scheduled_at=_dt(12, 9, 12),
                sent_at=_dt(12, 9, 12),
                status="sent",
            ),
            Notification(
                id="00000000-0000-0000-0000-00000000e002",
                user_id=USER_IDS[0],
                type="important_email",
                title="字节跳动 校园招聘：面试安排确认",
                body="11 月 18 日 14:00 线上初面",
                deeplink="/emails/" + EMAIL_INTERVIEW,
                email_id=EMAIL_INTERVIEW,
                scheduled_at=_dt(12, 8, 45),
                sent_at=_dt(12, 8, 45),
                status="sent",
            ),
            Notification(
                id="00000000-0000-0000-0000-00000000e003",
                user_id=USER_IDS[0],
                type="daily_digest",
                title="今天有 2 封邮件需要你处理",
                body="奖学金材料提交、字节跳动面试安排",
                deeplink="/inbox",
                scheduled_at=_dt(12, 8, 0),
                sent_at=_dt(12, 8, 0),
                status="sent",
            ),
            Notification(
                id="00000000-0000-0000-0000-00000000e004",
                user_id=USER_IDS[2],
                type="important_email",
                title="CVPR Workshop 组委会：征稿通知",
                body="12 月 15 日 23:59 AoE 截稿",
                deeplink="/emails/" + EMAIL_CFP,
                email_id=EMAIL_CFP,
                scheduled_at=_dt(9, 15, 20),
                sent_at=_dt(9, 15, 20),
                status="sent",
            ),
            Notification(
                id="00000000-0000-0000-0000-00000000e005",
                user_id=USER_IDS[1],
                type="important_email",
                title="阿里云：11 月账单已出",
                body="本期账单 ¥219.12，请核对 ECS 与 CDN 用量",
                deeplink="/emails/" + EMAIL_CLOUD_BILL,
                email_id=EMAIL_CLOUD_BILL,
                scheduled_at=_dt(12, 7, 20),
                sent_at=_dt(12, 7, 20),
                status="sent",
            ),
        ]
    )

    session.add_all(
        [
            Device(
                id="00000000-0000-0000-0000-00000000f001",
                user_id=USER_IDS[0],
                platform="ios",
                push_token="demo-push-token-u1",
                app_version="1.0.0",
                timezone="Asia/Shanghai",
                last_active_at=_dt(12, 14, 22),
            ),
            Device(
                id="00000000-0000-0000-0000-00000000f002",
                user_id=USER_IDS[2],
                platform="ios",
                push_token="demo-push-token-u3",
                app_version="1.0.0",
                timezone="Asia/Shanghai",
                last_active_at=_dt(11, 20, 8),
            ),
        ]
    )

    session.add(
        AuthSession(
            id="00000000-0000-0000-0000-00000000a601",
            user_id=USER_IDS[0],
            device_id="00000000-0000-0000-0000-00000000f001",
            refresh_token_hash=hashlib.sha256(b"demo-refresh-token-u1").hexdigest(),
            status="active",
            expires_at=_dt(30, 23, 59),
            last_used_at=_dt(12, 14, 22),
        )
    )

    session.add_all(
        [
            ProfileChange(
                id="00000000-0000-0000-0000-00000000a701",
                user_id=USER_IDS[0],
                version_from=1,
                version_to=2,
                diff={"topics": {"added": ["career"]}},
                source="onboarding",
                confirmed_at=_dt(2, 10, 0),
            ),
            ProfileChange(
                id="00000000-0000-0000-0000-00000000a702",
                user_id=USER_IDS[2],
                version_from=1,
                version_to=2,
                diff={"research_directions": {"old": [], "new": ["高效推理", "模型压缩"]}},
                source="onboarding",
                confirmed_at=_dt(2, 10, 30),
            ),
        ]
    )

    consent_types = ("terms", "privacy", "email_processing")
    consent_versions = {"terms": "1.0", "privacy": "1.0", "email_processing": "1.0"}
    consents = []
    for user_index, user_id in enumerate(USER_IDS):
        for type_index, consent_type in enumerate(consent_types):
            consents.append(
                ConsentRecord(
                    id=(f"00000000-0000-0000-0000-00000000a8{user_index}{type_index}"),
                    user_id=user_id,
                    consent_type=consent_type,
                    version=consent_versions[consent_type],
                    granted_at=_dt(1, 10, 0),
                    ip_hash="demo-ip-hash",
                )
            )
    session.add_all(consents)

    session.add_all(
        [
            AuditLog(
                id="00000000-0000-0000-0000-00000000a901",
                user_id=USER_IDS[0],
                event="login",
                target="wechat",
                result="success",
                ip_hash="demo-ip-hash",
                created_at=_dt(12, 14, 22),
            ),
            AuditLog(
                id="00000000-0000-0000-0000-00000000a902",
                user_id=USER_IDS[0],
                event="mailbox_bind",
                target="yuxin.luo@school.edu",
                result="success",
                ip_hash="demo-ip-hash",
                created_at=_dt(1, 10, 5),
            ),
            AuditLog(
                id="00000000-0000-0000-0000-00000000a903",
                user_id=USER_IDS[0],
                event="token_refresh",
                target="ios",
                result="success",
                ip_hash="demo-ip-hash",
                created_at=_dt(12, 14, 20),
            ),
        ]
    )

    topic_map = {
        "00000000-0000-0000-0000-000000000701": [("scholarship", 35)],
        "00000000-0000-0000-0000-000000000702": [("career", 35)],
        "00000000-0000-0000-0000-000000000704": [("campus", 10)],
        "00000000-0000-0000-0000-000000000705": [("lab", 15)],
        "00000000-0000-0000-0000-000000000706": [("billing", 35)],
        "00000000-0000-0000-0000-000000000707": [("custom", 30)],
        "00000000-0000-0000-0000-000000000708": [("career", 20)],
        "00000000-0000-0000-0000-000000000709": [("academic", 35)],
    }
    links = []
    for index, assessment in enumerate(assessments, start=1):
        matches = topic_map.get(assessment.id, [])
        if not matches:
            continue
        assessment.topics = [code for code, _ in matches]
        for code, weight in matches:
            links.append(
                AssessmentTopic(
                    id=f"00000000-0000-0000-0000-000000000b{index:02d}",
                    assessment_id=assessment.id,
                    topic_code=code,
                    weight=weight,
                )
            )
    session.add_all(links)


async def seed(reset: bool = False) -> None:
    """插入演示用户、画像、邮箱、邮件、附件、研判、反馈和动作。"""
    database_url = database_url_from_env()
    engine = create_engine(database_url)
    session_factory = create_session_factory(engine)

    try:
        async with session_factory() as session:
            if reset:
                await _reset_demo(session)

            existing = await session.get(User, USER_IDS[0])
            if existing is not None:
                print("demo data already exists; skip (use --reset to rebuild)")
                return

            users = [
                User(
                    id=USER_IDS[0],
                    login_email="yuxin.luo@school.edu",
                    display_name="罗雨欣",
                    status="active",
                    onboarding_state="profile_done",
                    last_login_at=_dt(12, 14, 22),
                ),
                User(
                    id=USER_IDS[1],
                    login_email="chen.mo@dev.io",
                    display_name="陈默",
                    status="active",
                    onboarding_state="mailbox_done",
                    last_login_at=_dt(12, 9, 41),
                ),
                User(
                    id=USER_IDS[2],
                    login_email="zhixia.lin@stu.edu",
                    display_name="林知夏",
                    status="active",
                    onboarding_state="profile_done",
                    last_login_at=_dt(11, 20, 8),
                ),
            ]
            session.add_all(users)
            await session.flush()

            personas = [
                UserPersona(
                    id=PERSONA_STUDENT,
                    user_id=USER_IDS[0],
                    name="学生",
                    subtitle="本科在读 · 信息管理",
                    description="关注奖学金、教务通知、校园服务与课程安排。",
                    topics=["奖学金通知", "教务与选课", "校园服务"],
                    priority="high",
                    is_active=True,
                ),
                UserPersona(
                    id=PERSONA_JOB,
                    user_id=USER_IDS[0],
                    name="求职者",
                    subtitle="2027 届校招",
                    description="关注实习与校招流程、面试安排和简历进度。",
                    topics=["实习与校招", "面试安排"],
                    priority="normal",
                    is_active=True,
                ),
                UserPersona(
                    id=PERSONA_DEV,
                    user_id=USER_IDS[1],
                    name="独立开发者",
                    subtitle="SaaS 与工具类产品",
                    description="关注云服务账单、域名续费、产品订阅与客户邮件。",
                    topics=["云服务与账单", "客户与订阅"],
                    priority="high",
                    is_active=True,
                ),
                UserPersona(
                    id=PERSONA_OSS,
                    user_id=USER_IDS[1],
                    name="开源维护者",
                    subtitle="mailcue-kit 项目负责人",
                    description="关注 PR 评审请求、Issue 提醒与社区活动。",
                    topics=["PR 与 Issue", "社区活动"],
                    priority="normal",
                    is_active=True,
                ),
                UserPersona(
                    id=PERSONA_GRAD,
                    user_id=USER_IDS[2],
                    name="研究生",
                    subtitle="计算机视觉方向",
                    description="关注学术会议、论文截稿与导师通知。",
                    topics=["学术会议", "论文与投稿"],
                    priority="high",
                    is_active=True,
                ),
                UserPersona(
                    id=PERSONA_INTERN,
                    user_id=USER_IDS[2],
                    name="实习生",
                    subtitle="某研究院 · 算法组",
                    description="关注实习周报、例会与任务分派。",
                    topics=["实习工作", "团队例会"],
                    priority="normal",
                    is_active=True,
                ),
            ]
            session.add_all(personas)
            await session.flush()

            mailboxes = [
                Mailbox(
                    id=MAILBOX_SCHOOL,
                    user_id=USER_IDS[0],
                    provider="icloud",
                    address="yuxin.luo@school.edu",
                    status="active",
                    last_sync_at=_dt(12, 14, 20),
                ),
                Mailbox(
                    id=MAILBOX_WORK,
                    user_id=USER_IDS[0],
                    provider="gmail",
                    address="luo.work@gmail.com",
                    status="active",
                    last_sync_at=_dt(12, 14, 18),
                ),
                Mailbox(
                    id=MAILBOX_DEV,
                    user_id=USER_IDS[1],
                    provider="gmail",
                    address="chen.mo@gmail.com",
                    status="active",
                    last_sync_at=_dt(12, 9, 40),
                ),
                Mailbox(
                    id=MAILBOX_OUTLOOK,
                    user_id=USER_IDS[1],
                    provider="outlook",
                    address="chen.mo@outlook.com",
                    status="active",
                    last_sync_at=_dt(12, 9, 12),
                ),
                Mailbox(
                    id=MAILBOX_GRAD,
                    user_id=USER_IDS[2],
                    provider="icloud",
                    address="zhixia.lin@stu.edu",
                    status="active",
                    last_sync_at=_dt(11, 20, 5),
                ),
            ]
            session.add_all(mailboxes)
            await session.flush()

            scholarship_png = _png(480, 220, (10, 132, 255), (94, 92, 230))
            cfp_png = _png(480, 220, (255, 159, 10), (255, 69, 58))
            ics_text = (
                "BEGIN:VCALENDAR\r\nVERSION:2.0\r\nPRODID:-//MailKitAI//Demo//CN\r\n"
                "BEGIN:VEVENT\r\nUID:interview-20261118@mailcue.demo\r\n"
                "DTSTART:20261118T060000Z\r\nDTEND:20261118T070000Z\r\n"
                "SUMMARY:字节跳动线上初面\r\nLOCATION:飞书会议\r\n"
                "DESCRIPTION:请提前 10 分钟进入会议并准备自我介绍。\r\n"
                "END:VEVENT\r\nEND:VCALENDAR\r\n"
            ).encode()
            form_text = (
                "2026 年秋季奖学金申请表（模板）\n\n"
                "姓名：\n学号：\n学院：\n专业：\n\n"
                "请如实填写成绩排名、获奖情况与个人陈述，正反面打印后提交。\n"
            ).encode()
            bill_csv = (
                "服务,资源,用量,金额(元)\n"
                "ECS,2 vCPU / 4 GiB,744 小时,186.00\n"
                "OSS,标准存储,52 GB,6.24\n"
                "CDN,流量,128 GB,26.88\n"
                "合计,,,219.12\n"
            ).encode()

            emails = [
                Email(
                    id=EMAIL_SCHOLARSHIP,
                    mailbox_id=MAILBOX_SCHOOL,
                    provider_message_id="demo-scholarship-001",
                    subject="2026 年秋季奖学金评定材料开始收取",
                    sender_name="学工办 · 张老师",
                    sender_address="student-affairs@school.edu",
                    recipients=["yuxin.luo@school.edu"],
                    received_at=_dt(12, 9, 12),
                    status="pending",
                    has_attachments=True,
                    body_text=(
                        "罗雨欣同学：\n\n2026 年秋季奖学金评定材料现已开始收取，"
                        "请于 11 月 20 日 18:00 前提交成绩单与申请表。\n\n"
                        "提交方式：学工系统线上提交，逾期不再受理。\n\n学生工作办公室"
                    ),
                    body_html=_html(
                        '<p style="margin:0 0 12px;">罗雨欣同学：</p>'
                        '<p style="margin:0 0 12px;">2026 年秋季奖学金评定材料现已开始收取，'
                        "请于 <strong>11 月 20 日 18:00</strong> 前完成提交。</p>"
                        '<table style="border-collapse:collapse;width:100%;margin:12px 0;font-size:13px;">'
                        '<tr style="background:#f5f5f7;">'
                        '<th style="text-align:left;padding:8px;border:1px solid #e5e5ea;">材料</th>'
                        '<th style="text-align:left;padding:8px;border:1px solid #e5e5ea;">要求</th></tr>'
                        '<tr><td style="padding:8px;border:1px solid #e5e5ea;">成绩单</td>'
                        '<td style="padding:8px;border:1px solid #e5e5ea;">教务系统导出并加盖学院章</td></tr>'
                        '<tr><td style="padding:8px;border:1px solid #e5e5ea;">申请表</td>'
                        '<td style="padding:8px;border:1px solid #e5e5ea;">见附件模板，正反面打印</td></tr>'
                        "</table>"
                        '<p style="margin:0 0 12px;">提交方式：学工系统线上提交，逾期不再受理。</p>'
                        '<p style="margin:0;color:#6e6e73;font-size:12px;">学生工作办公室</p>'
                    ),
                ),
                Email(
                    id=EMAIL_INTERVIEW,
                    mailbox_id=MAILBOX_WORK,
                    provider_message_id="demo-interview-001",
                    subject="简历初筛通过：字节跳动线上初面安排",
                    sender_name="字节跳动 校园招聘",
                    sender_address="campus@bytedance.com",
                    recipients=["luo.work@gmail.com"],
                    received_at=_dt(12, 8, 40),
                    status="pending",
                    has_attachments=True,
                    body_text=(
                        "罗雨欣你好：\n\n恭喜通过简历初筛，邀请你参加 11 月 18 日 14:00 的线上初面。\n"
                        "会议链接与日历文件见附件，请提前 10 分钟进入。\n\n字节跳动校园招聘"
                    ),
                    body_html=_html(
                        '<p style="margin:0 0 12px;">罗雨欣你好：</p>'
                        '<p style="margin:0 0 12px;">恭喜通过简历初筛，邀请你参加 '
                        "<strong>11 月 18 日 14:00</strong> 的线上初面。</p>"
                        '<div style="padding:12px;border-radius:10px;background:#f5f5f7;margin:12px 0;">'
                        '<p style="margin:0 0 4px;"><strong>面试岗位</strong>：产品运营实习生</p>'
                        '<p style="margin:0 0 4px;"><strong>面试形式</strong>：飞书视频会议</p>'
                        '<p style="margin:0;"><strong>预计时长</strong>：45 分钟</p></div>'
                        '<p style="margin:0 0 12px;">会议链接与日历文件见附件，请提前 10 分钟进入。</p>'
                        '<p style="margin:0;color:#6e6e73;font-size:12px;">字节跳动校园招聘</p>'
                    ),
                ),
                Email(
                    id=EMAIL_GITHUB,
                    mailbox_id=MAILBOX_SCHOOL,
                    provider_message_id="demo-github-001",
                    subject="你关注的仓库发布了新版本 v2.4.0",
                    sender_name="GitHub",
                    sender_address="notifications@github.com",
                    recipients=["yuxin.luo@school.edu"],
                    received_at=_dt(11, 18, 20),
                    status="archived",
                    has_attachments=False,
                    body_text=(
                        "mailcue-kit 发布了 v2.4.0。\n\n本次更新包含 12 个提交、3 个新特性和若干修复。\n"
                        "查看完整发布说明：https://github.com/example/mailcue-kit/releases"
                    ),
                    body_html=_html(
                        '<p style="margin:0 0 12px;"><strong>mailcue-kit</strong> 发布了 '
                        "<strong>v2.4.0</strong>。</p>"
                        '<ul style="margin:0 0 12px;padding-left:20px;">'
                        "<li>新增批量归档 API</li><li>优化 IMAP 同步重试</li>"
                        "<li>修复附件文件名解码问题</li></ul>"
                        '<p style="margin:0;color:#6e6e73;font-size:12px;">'
                        "你收到这封邮件是因为 Watch 了该仓库。</p>"
                    ),
                ),
                Email(
                    id=EMAIL_MEAL,
                    mailbox_id=MAILBOX_SCHOOL,
                    provider_message_id="demo-meal-001",
                    subject="11 月校园卡餐补已到账",
                    sender_name="校园卡服务中心",
                    sender_address="card@school.edu",
                    recipients=["yuxin.luo@school.edu"],
                    received_at=_dt(10, 10, 5),
                    status="archived",
                    has_attachments=False,
                    body_text="同学你好：\n\n11 月餐补 200 元已发放至校园卡账户，无需操作。\n\n校园卡服务中心",
                    body_html=_html(
                        '<p style="margin:0 0 12px;">同学你好：</p>'
                        '<p style="margin:0 0 12px;">11 月餐补 <strong>200 元</strong>'
                        "已发放至校园卡账户，无需操作。</p>"
                        '<p style="margin:0;color:#6e6e73;font-size:12px;">校园卡服务中心</p>'
                    ),
                ),
                Email(
                    id=EMAIL_MEETING,
                    mailbox_id=MAILBOX_SCHOOL,
                    provider_message_id="demo-meeting-001",
                    subject="明天下午临时组会（15:00 实验室）",
                    sender_name="王导师",
                    sender_address="advisor@school.edu",
                    recipients=["yuxin.luo@school.edu"],
                    received_at=_dt(10, 16, 30),
                    status="pending",
                    has_attachments=False,
                    body_text="雨欣：\n\n明天下午 3 点在实验室开个短会，同步一下课题进展，大概一小时。\n\n王老师",
                    body_html=_html(
                        '<p style="margin:0 0 12px;">雨欣：</p>'
                        '<p style="margin:0 0 12px;">明天下午 <strong>3 点</strong> 在实验室开个短会，'
                        "同步一下课题进展，大概一小时。</p>"
                        '<p style="margin:0;">王老师</p>'
                    ),
                ),
                Email(
                    id=EMAIL_CLOUD_BILL,
                    mailbox_id=MAILBOX_DEV,
                    provider_message_id="demo-cloud-001",
                    subject="阿里云 11 月账单已出：¥219.12",
                    sender_name="阿里云",
                    sender_address="billing@aliyun.com",
                    recipients=["chen.mo@gmail.com"],
                    received_at=_dt(12, 7, 10),
                    status="pending",
                    has_attachments=True,
                    body_text=(
                        "尊敬的陈默：\n\n您 11 月的云服务账单为 219.12 元，"
                        "其中 ECS 186.00 元、OSS 6.24 元、CDN 26.88 元。\n\n请及时核对。"
                    ),
                    body_html=_html(
                        '<p style="margin:0 0 12px;">尊敬的陈默：</p>'
                        '<p style="margin:0 0 12px;">您 11 月的云服务账单为 '
                        "<strong>¥219.12</strong>。</p>"
                        '<table style="border-collapse:collapse;width:100%;font-size:13px;">'
                        '<tr style="background:#f5f5f7;">'
                        '<th style="text-align:left;padding:8px;border:1px solid #e5e5ea;">服务</th>'
                        '<th style="text-align:right;padding:8px;border:1px solid #e5e5ea;">金额</th></tr>'
                        '<tr><td style="padding:8px;border:1px solid #e5e5ea;">ECS</td>'
                        '<td style="text-align:right;padding:8px;border:1px solid #e5e5ea;">¥186.00</td></tr>'
                        '<tr><td style="padding:8px;border:1px solid #e5e5ea;">OSS</td>'
                        '<td style="text-align:right;padding:8px;border:1px solid #e5e5ea;">¥6.24</td></tr>'
                        '<tr><td style="padding:8px;border:1px solid #e5e5ea;">CDN</td>'
                        '<td style="text-align:right;padding:8px;border:1px solid #e5e5ea;">¥26.88</td></tr>'
                        "</table>"
                        '<p style="margin:12px 0 0;color:#6e6e73;font-size:12px;">明细见附件。</p>'
                    ),
                ),
                Email(
                    id=EMAIL_PR_REVIEW,
                    mailbox_id=MAILBOX_OUTLOOK,
                    provider_message_id="demo-pr-001",
                    subject="[mailcue-kit] PR #128 请求评审：批量归档接口",
                    sender_name="GitHub",
                    sender_address="notifications@github.com",
                    recipients=["chen.mo@outlook.com"],
                    received_at=_dt(11, 21, 45),
                    status="pending",
                    has_attachments=False,
                    body_text=(
                        "chen-mo 请求你评审 PR #128「feat: batch archive API」。\n"
                        "该 PR 包含 9 个文件的修改，CI 已通过。"
                    ),
                    body_html=_html(
                        '<p style="margin:0 0 12px;"><strong>chen-mo</strong> 请求你评审 '
                        "<strong>PR #128</strong>「feat: batch archive API」。</p>"
                        '<p style="margin:0 0 12px;">该 PR 包含 9 个文件的修改，CI 已通过。</p>'
                        '<p style="margin:0;color:#6e6e73;font-size:12px;">'
                        "作为 CODEOWNERS，你的评审是合并前置条件。</p>"
                    ),
                ),
                Email(
                    id=EMAIL_WEEKLY,
                    mailbox_id=MAILBOX_GRAD,
                    provider_message_id="demo-weekly-001",
                    subject="算法组周报提交提醒（本周五 18:00 前）",
                    sender_name="研究院 · 行政",
                    sender_address="admin@lab.edu",
                    recipients=["zhixia.lin@stu.edu"],
                    received_at=_dt(11, 9, 30),
                    status="pending",
                    has_attachments=False,
                    body_text="知夏：\n\n本周周报请于周五 18:00 前提交到共享文档，内容包括实验进展与下周计划。\n\n行政组",
                    body_html=_html(
                        '<p style="margin:0 0 12px;">知夏：</p>'
                        '<p style="margin:0 0 12px;">本周周报请于 <strong>周五 18:00</strong> 前'
                        "提交到共享文档，内容包括实验进展与下周计划。</p>"
                        '<p style="margin:0;color:#6e6e73;font-size:12px;">行政组</p>'
                    ),
                ),
                Email(
                    id=EMAIL_CFP,
                    mailbox_id=MAILBOX_GRAD,
                    provider_message_id="demo-cfp-001",
                    subject="CVPR 2027 Workshop 征稿：截稿 12 月 15 日",
                    sender_name="CVPR Workshop 组委会",
                    sender_address="cfp@cvpr-workshop.org",
                    recipients=["zhixia.lin@stu.edu"],
                    received_at=_dt(9, 15, 12),
                    status="pending",
                    has_attachments=True,
                    body_text=(
                        "CVPR 2027 Workshop on Efficient Vision 现开放征稿，"
                        "截稿日期 12 月 15 日 23:59 AoE，录用通知 1 月 20 日。"
                    ),
                    body_html=_html(
                        '<p style="margin:0 0 12px;">CVPR 2027 Workshop on Efficient Vision '
                        "现开放征稿。</p>"
                        '<div style="padding:12px;border-radius:10px;background:#fff7ed;margin:12px 0;">'
                        '<p style="margin:0 0 4px;"><strong>截稿</strong>：12 月 15 日 23:59 AoE</p>'
                        '<p style="margin:0 0 4px;"><strong>录用通知</strong>：1 月 20 日</p>'
                        '<p style="margin:0;"><strong>篇幅</strong>：4–8 页（CVPR 模板）</p></div>'
                        '<p style="margin:0 0 12px;">征稿主题包括高效推理、模型压缩与边缘部署。</p>'
                        '<p style="margin:0;color:#6e6e73;font-size:12px;">CVPR Workshop 组委会</p>'
                    ),
                ),
                Email(
                    id=EMAIL_NEWSLETTER,
                    mailbox_id=MAILBOX_DEV,
                    provider_message_id="demo-newsletter-001",
                    subject="本周产品观察：AI 邮件助手赛道动态",
                    sender_name="Product Weekly",
                    sender_address="newsletter@productweekly.io",
                    recipients=["chen.mo@gmail.com"],
                    received_at=_dt(8, 8, 0),
                    status="archived",
                    has_attachments=False,
                    body_text="本周关注：AI 邮件助手的分类准确率、用户留存与隐私策略。",
                    body_html=_html(
                        '<p style="margin:0 0 12px;">本周关注：AI 邮件助手的分类准确率、'
                        "用户留存与隐私策略。</p>"
                        '<p style="margin:0;color:#6e6e73;font-size:12px;">'
                        "你订阅了 Product Weekly，可随时退订。</p>"
                    ),
                ),
            ]
            session.add_all(emails)
            await session.flush()

            attachments = [
                EmailAttachment(
                    id="00000000-0000-0000-0000-000000000601",
                    email_id=EMAIL_SCHOLARSHIP,
                    filename="奖学金申请表_模板.txt",
                    content_type="text/plain",
                    size_bytes=len(form_text),
                    content=form_text,
                ),
                EmailAttachment(
                    id="00000000-0000-0000-0000-000000000602",
                    email_id=EMAIL_SCHOLARSHIP,
                    filename="评定流程说明.png",
                    content_type="image/png",
                    size_bytes=len(scholarship_png),
                    content=scholarship_png,
                ),
                EmailAttachment(
                    id="00000000-0000-0000-0000-000000000603",
                    email_id=EMAIL_INTERVIEW,
                    filename="面试邀请.ics",
                    content_type="text/calendar",
                    size_bytes=len(ics_text),
                    content=ics_text,
                ),
                EmailAttachment(
                    id="00000000-0000-0000-0000-000000000604",
                    email_id=EMAIL_CLOUD_BILL,
                    filename="11月账单明细.csv",
                    content_type="text/csv",
                    size_bytes=len(bill_csv),
                    content=bill_csv,
                ),
                EmailAttachment(
                    id="00000000-0000-0000-0000-000000000605",
                    email_id=EMAIL_CFP,
                    filename="征稿通知.png",
                    content_type="image/png",
                    size_bytes=len(cfp_png),
                    content=cfp_png,
                ),
            ]
            session.add_all(attachments)
            await session.flush()

            assessments = [
                EmailAssessment(
                    id="00000000-0000-0000-0000-000000000701",
                    email_id=EMAIL_SCHOLARSHIP,
                    importance="important",
                    score=86,
                    confidence=0.91,
                    decision="push",
                    summary=(
                        "奖学金评定材料开始收件，需在 11 月 20 日 18:00 前提交成绩单与申请表，"
                        "附件中已附模板。"
                    ),
                    why_text="命中「学生」画像的奖学金主题，且带明确截止时间与两项待办。",
                    reasons=[
                        {
                            "type": "topic_match",
                            "code": "scholarship",
                            "label": "奖学金通知",
                            "weight": 35,
                        },
                        {"type": "deadline", "label": "明确截止时间", "weight": 25},
                        {"type": "action_item", "label": "包含待办事项", "weight": 15},
                    ],
                    extracted={
                        "deadline": "2026-11-20T18:00:00+08:00",
                        "action_items": ["提交成绩单", "提交申请表"],
                        "event": {
                            "title": "奖学金材料提交截止",
                            "start": "2026-11-20T18:00:00+08:00",
                            "end": "2026-11-20T18:30:00+08:00",
                            "location": "学工系统线上提交",
                        },
                    },
                    reasoning_steps=_reasoning(
                        parsed="已解析发件人、收件人、正文与 2 个附件（模板 + 流程图）。",
                        signals="识别到截止时间 11-20 18:00，动作项 2 个，含附件模板。",
                        persona="学生",
                        persona_detail="命中「学生」画像：奖学金通知、教务与选课。",
                        weight=35,
                        score_detail="基础分 26 + 画像匹配 35 + 截止时间 25 = 86。",
                        decision_detail="86 ≥ 70，判定为重要并推送提醒。",
                        decision_status="push",
                    ),
                    model_version="mailcue-triage-1.2",
                    status="success",
                    assessed_at=_dt(12, 9, 12),
                ),
                EmailAssessment(
                    id="00000000-0000-0000-0000-000000000702",
                    email_id=EMAIL_INTERVIEW,
                    importance="important",
                    score=78,
                    confidence=0.87,
                    decision="push",
                    summary="字节跳动校招初筛通过，11 月 18 日 14:00 线上初面。",
                    why_text="命中「求职者」画像的校招主题，包含明确面试时间与日历附件。",
                    reasons=[
                        {
                            "type": "topic_match",
                            "code": "career",
                            "label": "实习与校招",
                            "weight": 35,
                        },
                        {"type": "event", "label": "面试时间", "weight": 25},
                    ],
                    extracted={
                        "event": {
                            "title": "字节跳动线上初面",
                            "start": "2026-11-18T14:00:00+08:00",
                            "end": "2026-11-18T15:00:00+08:00",
                            "location": "飞书视频会议",
                        }
                    },
                    reasoning_steps=_reasoning(
                        parsed="已解析正文与日历附件（.ics）。",
                        signals="识别到面试时间 11-18 14:00、岗位与会议形式。",
                        persona="求职者",
                        persona_detail="命中「求职者」画像：实习与校招、面试安排。",
                        weight=35,
                        score_detail="基础分 28 + 画像匹配 35 + 日程 15 = 78。",
                        decision_detail="78 ≥ 70，判定为重要并推送。",
                        decision_status="push",
                    ),
                    model_version="mailcue-triage-1.2",
                    status="success",
                    assessed_at=_dt(12, 8, 40),
                ),
                EmailAssessment(
                    id="00000000-0000-0000-0000-000000000703",
                    email_id=EMAIL_GITHUB,
                    importance="low",
                    score=22,
                    confidence=0.93,
                    decision="archive",
                    summary="仓库发布新版本，属于低相关通知。",
                    why_text="通知类邮件，未命中当前画像的关注主题。",
                    reasons=[{"type": "low_relevance", "label": "通知类邮件", "weight": -20}],
                    extracted=None,
                    reasoning_steps=_reasoning(
                        parsed="已解析正文与链接。",
                        signals="识别为仓库发布通知，无待办与时间要求。",
                        persona="学生 / 求职者",
                        persona_detail="未命中「学生」与「求职者」画像的任何主题。",
                        weight=0,
                        score_detail="基础分 42 − 低相关 20 = 22。",
                        decision_detail="22 < 40，判定为低相关并归档。",
                        decision_status="archive",
                    ),
                    model_version="mailcue-triage-1.2",
                    status="success",
                    assessed_at=_dt(11, 18, 20),
                ),
                EmailAssessment(
                    id="00000000-0000-0000-0000-000000000704",
                    email_id=EMAIL_MEAL,
                    importance="normal",
                    score=35,
                    confidence=0.9,
                    decision="archive",
                    summary="11 月餐补 200 元已到账，无需处理。",
                    why_text="金额到账通知，无需用户操作。",
                    reasons=[{"type": "low_relevance", "label": "到账通知", "weight": -10}],
                    extracted={"amount": 200},
                    reasoning_steps=_reasoning(
                        parsed="已解析正文。",
                        signals="识别到金额 200 元与到账状态，无待办。",
                        persona="学生",
                        persona_detail="命中「校园服务」主题，但属于纯通知。",
                        weight=10,
                        score_detail="基础分 35 + 主题 10 − 无需操作 10 = 35。",
                        decision_detail="35 < 40，判定为归档。",
                        decision_status="archive",
                    ),
                    model_version="mailcue-triage-1.2",
                    status="success",
                    assessed_at=_dt(10, 10, 5),
                ),
                EmailAssessment(
                    id="00000000-0000-0000-0000-000000000705",
                    email_id=EMAIL_MEETING,
                    importance="normal",
                    score=42,
                    confidence=0.55,
                    decision="archive",
                    summary="导师通知明天下午临时组会。",
                    why_text="置信度较低：未明确日期，按规则先归档，用户随后捞回。",
                    reasons=[{"type": "low_confidence", "label": "置信度低于阈值", "weight": 0}],
                    extracted={
                        "event": {
                            "title": "临时组会",
                            "start": "2026-11-11T15:00:00+08:00",
                            "end": "2026-11-11T16:00:00+08:00",
                            "location": "实验室",
                        }
                    },
                    reasoning_steps=_reasoning(
                        parsed="已解析正文。",
                        signals="识别到「明天下午 3 点」「实验室」，但未给出具体日期。",
                        persona="学生",
                        persona_detail="命中「课程与导师」相关信号，但信息不完整。",
                        weight=15,
                        score_detail="基础分 27 + 主题 15 = 42，置信度仅 55%。",
                        decision_detail="置信度低于 60%，判定为归档并进入观察。",
                        decision_status="archive",
                    ),
                    model_version="mailcue-triage-1.2",
                    status="success",
                    assessed_at=_dt(10, 16, 30),
                ),
                EmailAssessment(
                    id="00000000-0000-0000-0000-000000000706",
                    email_id=EMAIL_CLOUD_BILL,
                    importance="important",
                    score=72,
                    confidence=0.84,
                    decision="push",
                    summary="阿里云 11 月账单 219.12 元，需核对 ECS 与 CDN 用量。",
                    why_text="命中「独立开发者」画像的云服务与账单主题，金额附明细。",
                    reasons=[
                        {
                            "type": "topic_match",
                            "code": "billing",
                            "label": "云服务与账单",
                            "weight": 35,
                        },
                        {"type": "amount", "label": "涉及金额", "weight": 15},
                    ],
                    extracted={
                        "amount": 219.12,
                        "action_items": ["核对 ECS 用量", "确认 CDN 流量是否异常"],
                    },
                    reasoning_steps=_reasoning(
                        parsed="已解析正文与 CSV 附件。",
                        signals="识别到账单金额 ¥219.12 与三项服务明细。",
                        persona="独立开发者",
                        persona_detail="命中「独立开发者」画像：云服务与账单。",
                        weight=35,
                        score_detail="基础分 22 + 画像匹配 35 + 金额 15 = 72。",
                        decision_detail="72 ≥ 70，判定为重要并推送。",
                        decision_status="push",
                    ),
                    model_version="mailcue-triage-1.2",
                    status="success",
                    assessed_at=_dt(12, 7, 10),
                ),
                EmailAssessment(
                    id="00000000-0000-0000-0000-000000000707",
                    email_id=EMAIL_PR_REVIEW,
                    importance="important",
                    score=69,
                    confidence=0.78,
                    decision="push",
                    summary="开源项目 PR #128 请求评审，CI 已通过。",
                    why_text="命中「开源维护者」画像，且你是合并前置的 CODEOWNER。",
                    reasons=[
                        {
                            "type": "topic_match",
                            "code": "oss",
                            "label": "PR 与 Issue",
                            "weight": 30,
                        },
                        {"type": "role_required", "label": "需要你评审", "weight": 20},
                    ],
                    extracted={"action_items": ["评审 PR #128"]},
                    reasoning_steps=_reasoning(
                        parsed="已解析正文与 GitHub 事件。",
                        signals="识别到 PR 编号、评审请求与 CI 状态。",
                        persona="开源维护者",
                        persona_detail="命中「开源维护者」画像：PR 与 Issue。",
                        weight=30,
                        score_detail="基础分 19 + 画像匹配 30 + 角色必需 20 = 69。",
                        decision_detail="69 接近阈值，结合角色必需，判定为推送。",
                        decision_status="push",
                    ),
                    model_version="mailcue-triage-1.2",
                    status="success",
                    assessed_at=_dt(11, 21, 45),
                ),
                EmailAssessment(
                    id="00000000-0000-0000-0000-000000000708",
                    email_id=EMAIL_WEEKLY,
                    importance="normal",
                    score=55,
                    confidence=0.66,
                    decision="digest",
                    summary="算法组周报提交提醒，截止本周五 18:00。",
                    why_text="命中「实习生」画像的工作事务，不紧急，放入摘要。",
                    reasons=[
                        {
                            "type": "topic_match",
                            "code": "intern",
                            "label": "实习工作",
                            "weight": 20,
                        },
                        {"type": "deadline", "label": "明确截止时间", "weight": 20},
                    ],
                    extracted={
                        "deadline": "2026-11-13T18:00:00+08:00",
                        "action_items": ["提交周报"],
                    },
                    reasoning_steps=_reasoning(
                        parsed="已解析正文。",
                        signals="识别到截止时间周五 18:00 与提交内容。",
                        persona="实习生",
                        persona_detail="命中「实习生」画像：实习工作、团队例会。",
                        weight=20,
                        score_detail="基础分 15 + 画像匹配 20 + 截止时间 20 = 55。",
                        decision_detail="40 ≤ 55 < 70，判定为摘要提醒。",
                        decision_status="digest",
                    ),
                    model_version="mailcue-triage-1.2",
                    status="success",
                    assessed_at=_dt(11, 9, 30),
                ),
                EmailAssessment(
                    id="00000000-0000-0000-0000-000000000709",
                    email_id=EMAIL_CFP,
                    importance="important",
                    score=74,
                    confidence=0.81,
                    decision="push",
                    summary="CVPR 2027 Workshop 征稿，12 月 15 日截稿。",
                    why_text="命中「研究生」画像的学术会议主题，含明确截稿日期。",
                    reasons=[
                        {
                            "type": "topic_match",
                            "code": "academic",
                            "label": "学术会议",
                            "weight": 35,
                        },
                        {"type": "deadline", "label": "明确截稿时间", "weight": 20},
                    ],
                    extracted={
                        "deadline": "2026-12-15T23:59:00-12:00",
                        "action_items": ["确定投稿题目", "准备 4–8 页稿件"],
                        "event": {
                            "title": "CVPR 2027 Workshop 截稿",
                            "start": "2026-12-15T23:59:00-12:00",
                            "end": "2026-12-16T00:00:00-12:00",
                            "location": "线上投稿系统",
                        },
                    },
                    reasoning_steps=_reasoning(
                        parsed="已解析正文与征稿通知图片。",
                        signals="识别到截稿 12-15、篇幅要求与录用时间。",
                        persona="研究生",
                        persona_detail="命中「研究生」画像：学术会议、论文与投稿。",
                        weight=35,
                        score_detail="基础分 19 + 画像匹配 35 + 截止时间 20 = 74。",
                        decision_detail="74 ≥ 70，判定为重要并推送。",
                        decision_status="push",
                    ),
                    model_version="mailcue-triage-1.2",
                    status="success",
                    assessed_at=_dt(9, 15, 12),
                ),
                EmailAssessment(
                    id="00000000-0000-0000-0000-000000000710",
                    email_id=EMAIL_NEWSLETTER,
                    importance="low",
                    score=18,
                    confidence=0.95,
                    decision="archive",
                    summary="产品行业周报，与当前画像无直接关系。",
                    why_text="订阅类内容，未命中任何角色画像。",
                    reasons=[{"type": "low_relevance", "label": "订阅内容", "weight": -25}],
                    extracted=None,
                    reasoning_steps=_reasoning(
                        parsed="已解析正文与退订链接。",
                        signals="识别为订阅 newsletter，无待办与时间要求。",
                        persona="独立开发者 / 开源维护者",
                        persona_detail="未命中任何画像主题。",
                        weight=0,
                        score_detail="基础分 43 − 订阅低相关 25 = 18。",
                        decision_detail="18 < 40，判定为归档。",
                        decision_status="archive",
                    ),
                    model_version="mailcue-triage-1.2",
                    status="success",
                    assessed_at=_dt(8, 8, 0),
                ),
            ]
            session.add_all(assessments)
            await session.flush()

            feedback = [
                EmailFeedback(
                    id="00000000-0000-0000-0000-000000000801",
                    email_id=EMAIL_MEETING,
                    user_id=USER_IDS[0],
                    feedback_type="rescue",
                    note="这封很重要，差点错过。",
                    created_at=_dt(10, 17, 10),
                )
            ]
            actions = [
                EmailAction(
                    id="00000000-0000-0000-0000-000000000901",
                    email_id=EMAIL_SCHOLARSHIP,
                    user_id=USER_IDS[0],
                    action="calendar_add",
                    created_at=_dt(12, 9, 30),
                ),
                EmailAction(
                    id="00000000-0000-0000-0000-000000000902",
                    email_id=EMAIL_INTERVIEW,
                    user_id=USER_IDS[0],
                    action="calendar_add",
                    created_at=_dt(12, 8, 55),
                ),
                EmailAction(
                    id="00000000-0000-0000-0000-000000000903",
                    email_id=EMAIL_CLOUD_BILL,
                    user_id=USER_IDS[1],
                    action="remind",
                    created_at=_dt(12, 7, 40),
                ),
                EmailAction(
                    id="00000000-0000-0000-0000-000000000904",
                    email_id=EMAIL_CFP,
                    user_id=USER_IDS[2],
                    action="calendar_add",
                    created_at=_dt(9, 16, 2),
                ),
            ]
            session.add_all(feedback)
            session.add_all(actions)
            _seed_product_entities(session, assessments)
            await session.commit()

            print(
                "seeded demo data: "
                f"users={len(users)} personas={len(personas)} mailboxes={len(mailboxes)} "
                f"emails={len(emails)} attachments={len(attachments)} "
                f"assessments={len(assessments)} feedback={len(feedback)} "
                f"actions={len(actions)}"
            )
    finally:
        await engine.dispose()


def main() -> None:
    """命令行入口。"""
    parser = argparse.ArgumentParser(description="写入 MailKit 管理后台演示数据")
    parser.add_argument(
        "--reset",
        action="store_true",
        help="先删除既有演示数据再写入",
    )
    args = parser.parse_args()
    asyncio.run(seed(reset=args.reset))


if __name__ == "__main__":
    main()
