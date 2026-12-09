"""长计划多轮收集、生成与确认落日程测试。"""

from __future__ import annotations

import asyncio
import json
from datetime import UTC, datetime, timedelta

from shared.db.models import CalendarEvent, Mailbox, Plan, PlanItem
from sqlalchemy import select

from app.services import schedule_parser
from tests.helpers import auth_headers, register_user
from tests.test_emails import _bind


def test_long_plan_flow(api_factory, monkeypatch) -> None:
    """缺槽位追问，信息足够后出草稿，确认后落计划和日程。"""

    async def fake_chat(_settings, messages):
        system = messages[0]["content"]
        if "槽位抽取器" in system:
            return json.dumps(
                {
                    "goal": "学会游泳",
                    "end_date": "2027-01-01",
                    "current_level": "完全不会",
                    "weekly_hours": 3,
                    "constraints": "只能周末",
                    "ready": True,
                    "question": "",
                },
                ensure_ascii=False,
            )
        if "整体方案设计器" in system:
            return json.dumps(
                {
                    "title": "学会游泳计划",
                    "phases": [
                        {
                            "title": "熟悉水性",
                            "target_date": "2026-12-25",
                            "description": "能在浅水区独立行走、憋气。",
                        }
                    ],
                },
                ensure_ascii=False,
            )
        if "长计划拆解器" in system:
            return json.dumps(
                {
                    "title": "学会游泳计划",
                    "milestones": [
                        {
                            "title": "能连续漂浮 30 秒",
                            "target_date": "2026-12-25",
                            "description": "熟悉水性",
                        }
                    ],
                    "weekly_tasks": [
                        {
                            "week": 1,
                            "title": "熟悉水性",
                            "duration_minutes": 60,
                            "description": "呼吸和漂浮练习",
                        }
                    ],
                },
                ensure_ascii=False,
            )
        return json.dumps({"events": []}, ensure_ascii=False)

    monkeypatch.setattr(schedule_parser, "_default_chat", fake_chat)

    client, sender, factory = api_factory
    tokens = register_user((client, sender), "plan1@example.com")
    headers = auth_headers(tokens)

    first = client.post(
        "/chat/command",
        json={"text": "这学期要学会游泳"},
        headers=headers,
    ).json()
    assert first["task"] == "plan"
    assert "什么时候结束" in first["message"]

    draft = client.post(
        "/chat/command",
        json={"text": "1月1日结束，完全不会，每周3小时，只能周末"},
        headers=headers,
    ).json()
    assert draft["task"] == "plan"
    assert "整体方案" in draft["message"]
    assert "确认" in draft["message"]

    detail = client.post(
        "/chat/command",
        json={"text": "确认", "session_id": draft["session_id"]},
        headers=headers,
    ).json()
    assert detail["task"] == "plan"
    assert "详细计划" in detail["message"]
    assert "呼吸和漂浮练习" in detail["message"]

    confirmed = client.post(
        "/chat/command",
        json={"text": "确认", "session_id": detail["session_id"]},
        headers=headers,
    ).json()
    assert confirmed["task"] == "plan"
    assert "已创建" in confirmed["message"]
    assert confirmed["affected"] >= 1

    async def check() -> tuple[int, int, int]:
        async with factory() as session:
            plans = list(await session.scalars(select(Plan)))
            items = list(await session.scalars(select(PlanItem)))
            events = list(await session.scalars(select(CalendarEvent)))
            return len(plans), len(items), len(events)

    plan_count, item_count, event_count = asyncio.run(check())
    assert plan_count == 1
    assert item_count == 2
    assert event_count == 2

def test_plan_waits_for_weekly_hours(api_factory, monkeypatch) -> None:
    """模型返回 weekly_hours=0 / ready=false 时，必须继续追问，不能生成方案。"""

    async def fake_chat(_settings, messages):
        system = messages[0]["content"]
        if "槽位抽取器" in system:
            return json.dumps(
                {
                    "goal": "学会游泳",
                    "end_date": "2027-01-01",
                    "current_level": "完全不会",
                    "weekly_hours": 0,
                    "constraints": "",
                    "ready": False,
                    "question": "你每周大概能安排多少小时练习游泳？",
                },
                ensure_ascii=False,
            )
        return json.dumps({"events": []}, ensure_ascii=False)

    monkeypatch.setattr(schedule_parser, "_default_chat", fake_chat)
    client, sender, _ = api_factory
    tokens = register_user((client, sender), "plan-hours@example.com")
    headers = auth_headers(tokens)

    client.post(
        "/chat/command",
        json={"text": "我想学游泳"},
        headers=headers,
    )
    body = client.post(
        "/chat/command",
        json={"text": "1月1日结束，完全不会"},
        headers=headers,
    ).json()
    assert body["task"] == "plan"
    assert "每周" in body["message"]
    assert "整体方案" not in body["message"]


def test_plan_can_be_interrupted_and_resumed(
    api_factory, monkeypatch
) -> None:
    """计划里突然查邮件，先回答邮件；回来说继续计划能接上。"""

    async def fake_chat(_settings, messages):
        system = messages[0]["content"]
        if "槽位抽取器" in system:
            return json.dumps(
                {
                    "goal": "学会游泳",
                    "end_date": "2027-01-01",
                    "current_level": "完全不会",
                    "weekly_hours": 3,
                    "constraints": "",
                    "ready": True,
                    "question": "",
                },
                ensure_ascii=False,
            )
        if "整体方案设计器" in system:
            return json.dumps(
                {
                    "title": "学会游泳计划",
                    "phases": [
                        {
                            "title": "熟悉水性",
                            "target_date": "2026-12-25",
                            "description": "先适应水和呼吸。",
                        }
                    ],
                },
                ensure_ascii=False,
            )
        return json.dumps({"events": []}, ensure_ascii=False)

    monkeypatch.setattr(schedule_parser, "_default_chat", fake_chat)
    client, sender, _ = api_factory
    tokens = register_user((client, sender), "plan-interrupt@example.com")
    headers = auth_headers(tokens)

    client.post(
        "/chat/command",
        json={"text": "我想学游泳"},
        headers=headers,
    )
    outline = client.post(
        "/chat/command",
        json={"text": "1月1日结束，完全不会，每周3小时"},
        headers=headers,
    ).json()
    assert "整体方案" in outline["message"]

    interrupted = client.post(
        "/chat/command",
        json={
            "text": "有失物招领的邮件吗",
            "session_id": outline["session_id"],
        },
        headers=headers,
    ).json()
    assert interrupted["task"] == "email"

    resumed = client.post(
        "/chat/command",
        json={"text": "继续计划", "session_id": outline["session_id"]},
        headers=headers,
    ).json()
    assert resumed["task"] == "plan"
    assert "整体方案" in resumed["message"]

def test_plan_detail_can_be_revised_before_finalizing(
    api_factory, monkeypatch
) -> None:
    """详细计划阶段可以改某一周，确认后把新描述写进日程 notes。"""
    calls = {"detail": 0}

    async def fake_chat(_settings, messages):
        system = messages[0]["content"]
        prompt = messages[-1]["content"]
        if "槽位抽取器" in system:
            return json.dumps(
                {
                    "goal": "学会游泳",
                    "end_date": "2027-01-01",
                    "current_level": "完全不会",
                    "weekly_hours": 3,
                    "constraints": "",
                    "ready": True,
                    "question": "",
                },
                ensure_ascii=False,
            )
        if "整体方案设计器" in system:
            return json.dumps(
                {
                    "title": "学会游泳计划",
                    "phases": [
                        {
                            "title": "熟悉水性",
                            "target_date": "2026-12-25",
                            "description": "先适应水和呼吸。",
                        }
                    ],
                },
                ensure_ascii=False,
            )
        if "长计划拆解器" in system:
            calls["detail"] += 1
            description = (
                "第 1 周轻松版：每次 30 分钟，先玩水。"
                if "改轻松" in prompt
                else "第 1 周原计划：每次 60 分钟。"
            )
            return json.dumps(
                {
                    "title": "学会游泳计划",
                    "milestones": [
                        {
                            "title": "熟悉水性",
                            "target_date": "2026-12-25",
                            "description": "先适应水和呼吸。",
                        }
                    ],
                    "weekly_tasks": [
                        {
                            "week": 1,
                            "title": "熟悉水性",
                            "duration_minutes": 60,
                            "description": description,
                        }
                    ],
                },
                ensure_ascii=False,
            )
        return json.dumps({"events": []}, ensure_ascii=False)

    monkeypatch.setattr(schedule_parser, "_default_chat", fake_chat)
    client, sender, factory = api_factory
    tokens = register_user((client, sender), "plan-revise@example.com")
    headers = auth_headers(tokens)

    client.post(
        "/chat/command",
        json={"text": "我想学游泳"},
        headers=headers,
    )
    outline = client.post(
        "/chat/command",
        json={"text": "1月1日结束，完全不会，每周3小时"},
        headers=headers,
    ).json()
    detail = client.post(
        "/chat/command",
        json={"text": "确认", "session_id": outline["session_id"]},
        headers=headers,
    ).json()
    assert "第 1 周原计划" in detail["message"]

    revised = client.post(
        "/chat/command",
        json={
            "text": "第1周太紧，改轻松一点",
            "session_id": detail["session_id"],
        },
        headers=headers,
    ).json()
    assert "第 1 周轻松版" in revised["message"]

    confirmed = client.post(
        "/chat/command",
        json={"text": "确认", "session_id": revised["session_id"]},
        headers=headers,
    ).json()
    assert "已创建" in confirmed["message"]

    async def check() -> str:
        async with factory() as session:
            event = await session.scalar(
                select(CalendarEvent).where(
                    CalendarEvent.title == "计划：熟悉水性"
                )
            )
            assert event is not None
            return event.notes or ""

    assert "第 1 周轻松版" in asyncio.run(check())


def _seed_stored_plan(factory, address: str) -> str:
    async def seed() -> str:
        async with factory() as session:
            mailbox = await session.scalar(
                select(Mailbox).where(Mailbox.address == address)
            )
            assert mailbox is not None
            start = datetime.now(UTC) + timedelta(days=7)
            event = CalendarEvent(
                user_id=mailbox.user_id,
                title="里程碑：能连续漂浮 30 秒",
                start_at=start,
                end_at=start + timedelta(hours=1),
                all_day=True,
                status="active",
                source="manual",
                urgency="week",
                kind="notice",
            )
            session.add(event)
            await session.flush()
            plan = Plan(
                user_id=mailbox.user_id,
                title="学会游泳计划",
                goal="三个月学会蛙泳",
                status="active",
                start_date=start.date(),
                end_date=(start + timedelta(days=90)).date(),
            )
            session.add(plan)
            await session.flush()
            session.add_all(
                [
                    PlanItem(
                        plan_id=plan.id,
                        title="里程碑：能连续漂浮 30 秒",
                        description="熟悉水性",
                        kind="milestone",
                        scheduled_at=start,
                        status="pending",
                        sort_order=0,
                        calendar_event_id=event.id,
                    ),
                    PlanItem(
                        plan_id=plan.id,
                        title="计划：熟悉水性",
                        description="呼吸和漂浮练习",
                        kind="weekly",
                        scheduled_at=start,
                        duration_minutes=60,
                        status="pending",
                        sort_order=1,
                        calendar_event_id=event.id,
                    ),
                ]
            )
            await session.commit()
            return plan.id

    return asyncio.run(seed())


def test_plan_detail_and_delete(api_factory) -> None:
    """完整计划要列出全部条目；删除计划要同时删除关联日程。"""
    client, sender, factory = api_factory
    tokens = register_user((client, sender), "plan-detail@example.com")
    headers = auth_headers(tokens)
    _bind(client, sender, headers, "plan-detail-box@example.com")
    plan_id = _seed_stored_plan(factory, "plan-detail-box@example.com")

    first = client.post(
        "/chat/command",
        json={"text": "查看我的计划"},
        headers=headers,
    ).json()
    session_id = first["session_id"]
    assert first["task"] == "plan"
    assert "📋" in first["message"]

    detail = client.post(
        "/chat/command",
        json={"text": "列出完整的", "session_id": session_id},
        headers=headers,
    ).json()
    assert detail["task"] == "plan"
    assert "🏁 里程碑" in detail["message"]
    assert "📌 每周任务" in detail["message"]
    assert "能连续漂浮 30 秒" in detail["message"]
    assert "熟悉水性" in detail["message"]

    confirm = client.post(
        "/chat/command",
        json={"text": "删掉这个计划", "session_id": session_id},
        headers=headers,
    ).json()
    assert confirm["task"] == "plan"
    assert "确认删除" in confirm["message"]

    deleted = client.post(
        "/chat/command",
        json={"text": "确认删除", "session_id": session_id},
        headers=headers,
    ).json()
    assert deleted["task"] == "plan"
    assert "已删除计划" in deleted["message"]

    async def check() -> tuple[int, int]:
        async with factory() as session:
            plans = list(
                await session.scalars(select(Plan).where(Plan.id == plan_id))
            )
            events = list(
                await session.scalars(
                    select(CalendarEvent).where(
                        CalendarEvent.title == "里程碑：能连续漂浮 30 秒"
                    )
                )
            )
            return len(plans), len(events)

    assert asyncio.run(check()) == (0, 0)
