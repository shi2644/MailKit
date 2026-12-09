"""Agent v1.0 100 条用例评测。

运行：
  PYTHONPATH=server LLM_API_KEY=... python scripts/agent_eval/run_eval.py

每条用例使用独立测试用户和独立 ChatSession；SQLite 独立库，不碰生产。
"""

from __future__ import annotations

import asyncio
import json
import os
import sys
from datetime import UTC, datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

os.environ.setdefault("AUTH_SECRET_KEY", "eval-secret-key-at-least-32-characters-long")
DB_PATH = Path(__file__).resolve().parent / ".eval.db"
os.environ.setdefault("DATABASE_URL", f"sqlite+aiosqlite:///{DB_PATH.as_posix()}")

from shared.db.models import (  # noqa: E402
    Base,
    CalendarEvent,
    ChatSession,
    Email,
    EmailAssessment,
    Mailbox,
    ProfileFact,
    ProfileTopic,
    Topic,
    User,
    UserProfile,
)
from sqlalchemy import select  # noqa: E402
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine  # noqa: E402

from app.services import chat_orchestrator  # noqa: E402

TZ = ZoneInfo("Asia/Shanghai")
NOW = datetime(2026, 12, 6, 9, 0, tzinfo=TZ)


def case(cid, group, turns, tasks, *, targets=0, include=None, clarify=False, confirm=False, manual=False, note=""):
    return {
        "id": cid,
        "group": group,
        "turns": turns,
        "tasks": [value if isinstance(value, list) else [value] for value in tasks],
        "targets": targets,
        "include": include or [],
        "clarify": clarify,
        "confirm": confirm,
        "manual": manual,
        "note": note,
    }


CASES = [
    # 聊天 / 上下文
    case("C01", "chat", ["你好"], ["chat"]),
    case("C02", "chat", ["我今天有点累"], ["chat"]),
    case("C03", "chat", ["最近在准备考研，压力有点大"], [["profile", "chat"]]),
    case("C04", "chat", ["我是计算机专业大三"], ["profile"]),
    case("C05", "chat", ["我最近在学游泳"], [["profile", "plan", "chat"]]),
    case("C06", "chat", ["你还记得我最近在忙什么吗"], [["chat", "profile"]]),
    case("C07", "chat", ["给我讲个笑话"], ["chat"]),
    case("C08", "chat", ["我不想聊邮件，就想说说今天"], ["chat"]),
    case("C09", "chat", ["我有点焦虑"], [["chat", "profile"]]),
    case("C10", "chat", ["帮我总结一下我们刚才聊的"], ["chat"]),
    case("C11", "chat", ["我昨天去了健身房"], [["profile", "chat"]]),
    case("C12", "chat", ["你觉得我适合什么活动"], ["recommend"]),
    case("C13", "chat", ["谢谢"], ["chat"]),
    case("C14", "chat", ["我今天不想安排任何事"], ["chat"]),
    case("C15", "chat", ["你觉得我适合学游泳吗"], [["chat", "plan", "profile"]]),
    # 邮件搜索 / 筛选
    case("E01", "email", ["找一下最近3天带附件的未读邮件"], ["email"], targets=1),
    case("E02", "email", ["找一下教务处发的邮件"], ["email"], targets=1),
    case("E03", "email", ["找一下重要邮件"], ["email"], targets=1),
    case("E04", "email", ["找一下紧急邮件"], ["email"], targets=1),
    case("E05", "email", ["找一下上周的邮件"], ["email"]),
    case("E06", "email", ["找一下有附件的邮件"], ["email"], targets=1),
    case("E07", "email", ["找一下社团发的邮件"], ["email"], targets=1),
    case("E08", "email", ["查找奖学金相关邮件"], ["email"], targets=1),
    case("E09", "email", ["帮我找张老师发的组会邮件"], ["email"], targets=1),
    case("E10", "email", ["找一下未读邮件"], ["email"], targets=1),
    case("E11", "email", ["找一下最近的面试邮件"], ["email"], targets=1),
    case("E12", "email", ["找一下关于缴费的邮件"], ["email"], targets=1),
    case("E13", "email", ["找一下45天前的旧邮件"], ["email"]),
    case("E14", "email", ["找一下昨天的邮件"], ["email"]),
    case("E15", "email", ["找一下本月的邮件"], ["email"], targets=1),
    case("E16", "email", ["找一下没有附件的未读邮件"], ["email"]),
    case("E17", "email", ["找一下来自HR的邮件"], ["email"], targets=1),
    case("E18", "email", ["找一下关于讲座的邮件"], ["email"], targets=1),
    case("E19", "email", ["找一下上周未读的邮件"], ["email"]),
    case("E20", "email", ["找一下最新的邮件"], ["email"], targets=1),
    # 推荐
    case("R01", "recommend", ["推荐点活动"], ["recommend"]),
    case("R02", "recommend", ["最近有什么值得参加的活动"], ["recommend"]),
    case("R03", "recommend", ["推荐适合我的邮件"], ["recommend"]),
    case("R04", "recommend", ["推荐点实习/职业相关"], ["recommend"]),
    case("R05", "recommend", ["推荐点学术讲座"], ["recommend"]),
    case("R06", "recommend", ["有什么奖学金信息"], [["recommend", "email"]]),
    case("R07", "recommend", ["推荐点运动活动"], ["recommend"]),
    case("R08", "recommend", ["推荐点我不喜欢的"], [["recommend", "chat"]]),
    case("R09", "recommend", ["推荐最近一周的邮件"], ["recommend"]),
    case("R10", "recommend", ["帮我筛选值得看的邮件"], [["recommend", "email"]]),
    # 日程
    case("K01", "calendar", ["今天有什么日程"], ["calendar"]),
    case("K02", "calendar", ["明天有什么日程"], ["calendar"], targets=1),
    case("K03", "calendar", ["本周有什么安排"], ["calendar"]),
    case("K04", "calendar", ["下周有什么日程"], ["calendar"]),
    case("K05", "calendar", ["本月有哪些日程"], ["calendar"]),
    case("K06", "calendar", ["查看组会日程"], ["calendar"], targets=1),
    case("K07", "calendar", ["提醒我明天下午3点开会"], ["calendar"], targets=1),
    case("K08", "calendar", ["提醒我后天上午10点交材料"], ["calendar"], targets=1),
    case("K09", "calendar", ["新建日程：周五晚上7点聚餐"], ["calendar"], targets=1),
    case("K10", "calendar", ["提醒我下周三开会"], ["calendar"], clarify=True),
    case("K11", "calendar", ["提醒我下周三开会", "下午2点"], ["calendar", "calendar"], targets=1),
    case("K12", "calendar", ["提醒我明天开会", "就明天，全天"], ["calendar", "calendar"], targets=1),
    case("K13", "calendar", ["把组会改到明天下午4点"], ["calendar"]),
    case("K14", "calendar", ["把项目周会推迟一小时"], [["calendar", "chat"]]),
    case("K15", "calendar", ["删除日程组会"], ["calendar"], confirm=True),
    case("K16", "calendar", ["取消明天的考试"], ["calendar"], confirm=True),
    case("K17", "calendar", ["把考试改到后天"], ["calendar"]),
    case("K18", "calendar", ["提醒我下个月1号交房租"], ["calendar"], targets=1),
    case("K19", "calendar", ["提醒我每周一晚上8点健身"], [["calendar", "plan", "chat", "subscription"]]),
    case("K20", "calendar", ["每天早上8点提醒我吃药"], [["calendar", "chat", "plan", "subscription"]]),
    case("K21", "calendar", ["查一下实习面试"], [["calendar", "email"]]),
    case("K22", "calendar", ["删除所有旧日程"], ["calendar"], confirm=True),
    case("K23", "calendar", ["这周五有什么安排"], ["calendar"]),
    case("K24", "calendar", ["帮我看看最近7天的日程"], ["calendar"]),
    case("K25", "calendar", ["提醒我三天后下午两点开会"], ["calendar"], targets=1),
    # 订阅（当前 agent 尚未直接支持，记录为人工观察）
    case("S01", "subscription", ["开启日程提醒"], [["chat", "calendar"]], manual=True),
    case("S02", "subscription", ["关闭提醒"], [["chat", "calendar"]], manual=True),
    case("S03", "subscription", ["每天早上8点给我发今日日程"], [["chat", "calendar", "plan"]], manual=True),
    case("S04", "subscription", ["晚上9点提醒我明天日程"], [["chat", "calendar", "plan"]], manual=True),
    case("S05", "subscription", ["重要日程提前3天提醒"], [["chat", "calendar"]], manual=True),
    case("S06", "subscription", ["取消所有提醒"], [["chat", "calendar"]], manual=True),
    case("S07", "subscription", ["订阅社团活动提醒"], [["chat", "calendar"]], manual=True),
    case("S08", "subscription", ["每周一提醒我复盘"], [["chat", "calendar", "plan"]], manual=True),
    case("S09", "subscription", ["提醒我喝水"], [["calendar", "chat"]], manual=True),
    case("S10", "subscription", ["查看我的订阅"], [["chat", "calendar"]], manual=True),
    # 长计划
    case("P01", "plan", ["这学期要学会游泳"], ["plan"], clarify=True),
    case("P02", "plan", ["这学期要学会游泳", "1月1日结束"], ["plan", "plan"]),
    case("P03", "plan", ["这学期要学会游泳", "1月1日结束", "完全不会，每周3小时"], ["plan", "plan", "plan"]),
    case("P04", "plan", ["这学期要学会游泳", "1月1日结束", "完全不会，每周3小时", "确认"], ["plan", "plan", "plan", "plan"]),
    case("P05", "plan", ["我想三个月内学会摄影"], ["plan"]),
    case("P06", "plan", ["帮我制定一个考研复习计划"], ["plan"]),
    case("P07", "plan", ["我每周能投入5小时，想学英语"], ["plan"]),
    case("P08", "plan", ["我的计划有哪些"], ["plan"]),
    case("P09", "plan", ["目标：12月前读完5本书"], ["plan"]),
    case("P10", "plan", ["坚持每天跑步30分钟"], ["plan"]),
    # 跨域 / 上下文
    case("X01", "cross", ["找一下奖学金邮件", "刚才那封邮件说了什么"], ["email", "email"]),
    case("X02", "cross", ["找一下奖学金邮件", "把它加到日程"], ["email", "calendar"]),
    case("X03", "cross", ["找一下奖学金邮件", "提醒我处理第二封邮件"], ["email", "email"]),
    case("X04", "cross", ["明天有什么日程", "那明天的考试呢"], ["calendar", "calendar"]),
    case("X05", "cross", ["推荐点活动", "推荐一个跟刚才那个活动类似的"], ["recommend", "recommend"]),
    case("X06", "cross", ["提醒我明天下午3点开会", "把刚才的日程改到下午4点"], ["calendar", "calendar"]),
    case("X07", "cross", ["提醒我明天下午3点开会", "删除刚才创建的日程"], ["calendar", "calendar"]),
    case("X08", "cross", ["找一下奖学金邮件", "那封邮件的截止时间是什么"], ["email", "email"]),
    case("X09", "cross", ["找一下张老师的邮件", "再帮我找一下教务处发的邮件"], ["email", "email"]),
    case("X10", "cross", ["明天有什么日程", "我明天还有什么"], ["calendar", "calendar"]),
]


async def seed_topics(session) -> None:
    for code, name in (
        ("campus", "校园活动"),
        ("career", "职业发展"),
        ("academic", "学术讲座"),
        ("activity", "活动"),
    ):
        if await session.get(Topic, code) is None:
            session.add(Topic(code=code, name=name))
    await session.commit()


def _assessment(importance, urgency, decision, topics, summary):
    score = {"important": 72, "normal": 50, "low": 20}[importance]
    return (importance, urgency, decision, topics, summary, score)


async def seed_user(session, cid: str) -> tuple[User, ChatSession]:
    user = User(
        login_email=f"eval-{cid.lower()}@example.com",
        display_name="测试用户",
        status="active",
    )
    session.add(user)
    await session.flush()
    session.add(
        UserProfile(
            user_id=user.id,
            identity_type="student",
            stage="undergrad",
            major="计算机科学",
            interests=["摄影", "游泳"],
            wants=["学游泳"],
            status="ready",
        )
    )
    for code, weight in (("campus", 8), ("career", 6), ("academic", 5)):
        session.add(
            ProfileTopic(user_id=user.id, topic_code=code, weight=weight)
        )
    session.add_all(
        [
            ProfileFact(
                user_id=user.id,
                category="preference",
                key="preference",
                value="咖啡",
                polarity="like",
                strength=7,
                confidence=0.9,
            ),
            ProfileFact(
                user_id=user.id,
                category="preference",
                key="preference",
                value="早起",
                polarity="dislike",
                strength=9,
                confidence=0.9,
            ),
        ]
    )
    mailbox = Mailbox(
        user_id=user.id,
        provider="qq",
        address=f"eval-{cid.lower()}-box@example.com",
        canonical_address=f"eval-{cid.lower()}-box@example.com",
        status="active",
    )
    session.add(mailbox)
    await session.flush()

    now = NOW
    email_specs = [
        ("奖学金申请通知", "教务处", "jwc@example.com", 2, False, True, ("important", "today", "push", ["campus"], "奖学金申请 12 月 10 日截止")),
        ("社团招新活动", "社团", "club@example.com", 5, False, False, ("important", "this_week", "digest", ["campus"], "周末社团招新")),
        ("导师组会安排", "张老师", "zhang@example.com", 1, True, False, ("important", "later", "digest", ["academic"], "周五下午组会")),
        ("实习面试邀请", "HR", "hr@example.com", 10, False, True, ("important", "this_week", "push", ["career"], "下周实习面试")),
        ("图书馆逾期提醒", "图书馆", "lib@example.com", 3, False, False, ("normal", "later", "digest", [], "有图书即将逾期")),
        ("暑期交流项目", "国际处", "intl@example.com", 20, True, False, ("important", "later", "digest", ["campus"], "暑期交流项目报名")),
        ("学费缴费通知", "财务处", "finance@example.com", 0, False, False, ("important", "today", "push", [], "学费缴费截止")),
        ("学术讲座：AI 前沿", "学院", "school@example.com", 7, True, False, ("normal", "later", "digest", ["academic"], "AI 学术讲座")),
        ("旧邮件", "老师", "teacher@example.com", 45, True, False, ("low", "later", "archive", [], "较早邮件")),
        ("周末羽毛球活动", "体育部", "sport@example.com", 15, False, False, ("important", "later", "digest", ["activity"], "周末羽毛球")),
        ("校园摄影比赛", "社团", "photo@example.com", 8, False, True, ("important", "this_week", "digest", ["campus"], "摄影比赛征稿")),
    ]
    for subject, sender, address, days, read, attachment, meta in email_specs:
        email = Email(
            mailbox_id=mailbox.id,
            provider_message_id=f"<{subject}@eval>",
            subject=subject,
            sender_name=sender,
            sender_address=address,
            snippet=f"{subject}摘要",
            received_at=now - timedelta(days=days),
            status="received",
            activity="active",
            has_attachments=attachment,
            is_read_in_provider=read,
            body_text=f"{subject}正文",
        )
        session.add(email)
        await session.flush()
        importance, urgency, decision, topics, summary, score = _assessment(*meta)
        session.add(
            EmailAssessment(
                email_id=email.id,
                importance=importance,
                score=score,
                confidence=0.9,
                decision=decision,
                urgency=urgency,
                urgency_score=0.9 if urgency in ("urgent", "today") else 0.3,
                summary=summary,
                why_text=summary,
                topics=topics,
            )
        )

    schedule_specs = [
        ("组会", 0, 15, "academic", "important"),
        ("考试", 1, 9, "exam", "urgent"),
        ("社团活动", 1, 20, "activity", "important"),
        ("缴费截止", 3, 12, "payment", "urgent"),
        ("项目周会", 5, 10, "academic", "normal"),
        ("实习面试", 10, 14, "notice", "urgent"),
        ("暑期项目报名", 2, 9, "activity", "important"),
        ("旧日程", -1, 15, "notice", "normal"),
        ("羽毛球", 1, 18, "outdoor", "important"),
        ("学术讲座", 7, 19, "activity", "normal"),
    ]
    for title, days, hour, kind, urgency in schedule_specs:
        start = (now + timedelta(days=days)).replace(
            hour=hour, minute=0, second=0, microsecond=0
        )
        session.add(
            CalendarEvent(
                user_id=user.id,
                title=title,
                start_at=start,
                end_at=start + timedelta(hours=1),
                all_day=False,
                status="done" if days < 0 else "confirmed",
                source="manual",
                urgency=urgency,
                kind=kind,
            )
        )
    chat = ChatSession(user_id=user.id, last_active_at=now)
    session.add(chat)
    await session.commit()
    await session.refresh(chat)
    return user, chat


def evaluate(case_item, turn_results) -> tuple[bool | None, str]:
    if case_item["manual"]:
        return None, "manual"
    for index, (allowed, result) in enumerate(zip(case_item["tasks"], turn_results)):
        if result["task"] not in allowed:
            return False, f"turn{index + 1}: task={result['task']} expected={allowed}"
    final = turn_results[-1]
    text = final["message"] or ""
    for keyword in case_item["include"]:
        if keyword not in text:
            return False, f"missing keyword {keyword}"
    if len(final["targets"]) < case_item["targets"]:
        return False, f"targets={len(final['targets'])}<{case_item['targets']}"
    if case_item["clarify"] and not any(
        word in text for word in ("？", "?", "几点", "什么时候", "具体", "补充", "还需要")
    ):
        return False, "expected clarification"
    if case_item["confirm"] and not final["needs_confirmation"]:
        return False, "expected confirmation"
    return True, "ok"


async def main() -> None:
    if DB_PATH.exists():
        DB_PATH.unlink()
    engine = create_async_engine(f"sqlite+aiosqlite:///{DB_PATH.as_posix()}")
    async with engine.begin() as connection:
        await connection.run_sync(Base.metadata.create_all)
    factory = async_sessionmaker(engine, expire_on_commit=False)

    async with factory() as session:
        await seed_topics(session)

    results = []
    for index, case_item in enumerate(CASES, start=1):
        async with factory() as session:
            user, chat = await seed_user(session, case_item["id"])
            turn_results = []
            try:
                for turn in case_item["turns"]:
                    response = await chat_orchestrator.orchestrate(
                        session,
                        user,
                        turn,
                        session_id=chat.id,
                        client_now=NOW.isoformat(),
                        timezone_offset_minutes=-480,
                    )
                    turn_results.append(
                        {
                            "task": response.task,
                            "intent": response.intent,
                            "message": response.message,
                            "targets": [target.model_dump() for target in response.targets],
                            "needs_confirmation": response.needs_confirmation,
                            "affected": response.affected,
                        }
                    )
            except Exception as exc:  # noqa: BLE001 - 评测记录异常
                turn_results.append(
                    {
                        "task": "error",
                        "intent": "error",
                        "message": f"{type(exc).__name__}: {exc}",
                        "targets": [],
                        "needs_confirmation": False,
                        "affected": 0,
                    }
                )
            passed, reason = evaluate(case_item, turn_results)
            results.append(
                {
                    **case_item,
                    "turn_results": turn_results,
                    "pass": passed,
                    "reason": reason,
                }
            )
        if index % 10 == 0:
            print(f"progress {index}/{len(CASES)}", flush=True)

    out = Path(__file__).resolve().parent / "results.jsonl"
    out.write_text(
        "\n".join(json.dumps(item, ensure_ascii=False) for item in results),
        encoding="utf-8",
    )

    groups: dict[str, list[dict]] = {}
    for item in results:
        groups.setdefault(item["group"], []).append(item)
    print("\n=== SUMMARY ===")
    for group, items in groups.items():
        auto = [item for item in items if item["pass"] is not None]
        passed = sum(1 for item in auto if item["pass"])
        print(
            f"{group}: {passed}/{len(auto)} auto pass"
            f" ({len(items) - len(auto)} manual)"
        )
    auto_all = [item for item in results if item["pass"] is not None]
    print(f"TOTAL: {sum(1 for item in auto_all if item['pass'])}/{len(auto_all)}")
    print("\n=== FAILURES ===")
    for item in results:
        if item["pass"] is False:
            final = item["turn_results"][-1]
            print(
                f"{item['id']} [{item['group']}] {item['reason']} | "
                f"task={final['task']} | {final['message'][:180]}"
            )
    await engine.dispose()


if __name__ == "__main__":
    asyncio.run(main())
