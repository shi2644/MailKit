"""Agent 日程查询/修改/多轮补全测试。"""

from __future__ import annotations

import asyncio
import json
from datetime import UTC, datetime, timedelta
from zoneinfo import ZoneInfo

from shared.db.models import CalendarEvent, Mailbox
from sqlalchemy import select

from app.services import schedule_parser
from tests.helpers import auth_headers, register_user
from tests.test_emails import _bind

TZ = ZoneInfo("Asia/Shanghai")


def _seed_event(factory, address: str, title: str, start: datetime) -> str:
    async def seed() -> str:
        async with factory() as session:
            mailbox = await session.scalar(
                select(Mailbox).where(Mailbox.address == address)
            )
            assert mailbox is not None
            event = CalendarEvent(
                user_id=mailbox.user_id,
                title=title,
                start_at=start.astimezone(UTC),
                end_at=(start + timedelta(minutes=30)).astimezone(UTC),
                all_day=False,
                status="active",
                source="manual",
                urgency="week",
                kind="notice",
            )
            session.add(event)
            await session.commit()
            return event.id

    return asyncio.run(seed())


def _tomorrow_at(hour: int) -> datetime:
    today = datetime.now(TZ).replace(hour=0, minute=0, second=0, microsecond=0)
    return today + timedelta(days=1, hours=hour)


def test_calendar_query_tomorrow(api_factory) -> None:
    """查明天日程：时间范围明确，结果含标题和时间。"""
    client, sender, factory = api_factory
    tokens = register_user((client, sender), "cal1@example.com")
    headers = auth_headers(tokens)
    _bind(client, sender, headers, "cal1-box@example.com")
    _seed_event(factory, "cal1-box@example.com", "组会", _tomorrow_at(15))

    response = client.post(
        "/chat/command",
        json={"text": "明天有什么日程"},
        headers=headers,
    )
    body = response.json()
    assert body["task"] == "calendar"
    assert body["affected"] == 1
    assert "组会" in body["message"]
    assert "15:00" in body["message"]


def test_calendar_update_time(api_factory, monkeypatch) -> None:
    """改日程：解析新时间并更新原日程。"""
    client, sender, factory = api_factory
    tokens = register_user((client, sender), "cal2@example.com")
    headers = auth_headers(tokens)
    _bind(client, sender, headers, "cal2-box@example.com")
    start = _tomorrow_at(15)
    event_id = _seed_event(factory, "cal2-box@example.com", "组会", start)

    new_start = _tomorrow_at(16).isoformat()
    async def fake_chat(_settings, _messages):
        return json.dumps(
            {
                "events": [
                    {
                        "title": "组会",
                        "start": new_start,
                        "all_day": False,
                    }
                ]
            },
            ensure_ascii=False,
        )

    monkeypatch.setattr(schedule_parser, "_default_chat", fake_chat)

    response = client.post(
        "/chat/command",
        json={"text": "把组会改到明天下午4点"},
        headers=headers,
    )
    body = response.json()
    assert body["task"] == "calendar"
    assert body["affected"] == 1
    assert "16:00" in body["message"]

    async def check() -> datetime:
        async with factory() as session:
            event = await session.get(CalendarEvent, event_id)
            assert event is not None
            return event.start_at

    updated = asyncio.run(check())
    if updated.tzinfo is None:
        updated = updated.replace(tzinfo=UTC)
    assert updated.astimezone(TZ).hour == 16


def test_calendar_draft_keeps_pasted_notice_and_link(
    api_factory, monkeypatch
) -> None:
    """粘贴通知后补时间，标题和链接不能丢成“日程”。"""
    client, sender, factory = api_factory
    tokens = register_user((client, sender), "cal-notice@example.com")
    headers = auth_headers(tokens)
    _bind(client, sender, headers, "cal-notice-box@example.com")
    new_start = _tomorrow_at(10).isoformat()
    parser_inputs: list[str] = []

    async def fake_chat(_settings, messages):
        system = messages[0]["content"]
        if "日程 JSON 抽取器" not in system:
            return json.dumps(
                {"task": "calendar", "action": "create", "confidence": 1.0},
                ensure_ascii=False,
            )
        user_text = messages[-1]["content"]
        parser_inputs.append(user_text)
        if "明天上午10点" in user_text:
            return json.dumps(
                {
                    "events": [
                        {
                            "title": "日程",
                            "start": new_start,
                            "all_day": False,
                            "description": None,
                        }
                    ]
                },
                ensure_ascii=False,
            )
        return json.dumps({"events": []}, ensure_ascii=False)

    monkeypatch.setattr(schedule_parser, "_default_chat", fake_chat)

    first = client.post(
        "/chat/command",
        json={"text": "给我订一下日程"},
        headers=headers,
    ).json()
    assert "几点" in first["message"]

    notice = (
        "本学期Course and Teaching Evaluation 已开始。"
        "请登录OCTE system (https://octe.cuhk.edu.cn/a/login) 填写。"
    )
    second = client.post(
        "/chat/command",
        json={"text": notice},
        headers=headers,
    ).json()
    assert "明确时间" in second["message"]

    third = client.post(
        "/chat/command",
        json={"text": "明天上午10点"},
        headers=headers,
    ).json()
    assert "OCTE 教学评估" in third["message"]
    assert "https://octe.cuhk.edu.cn/a/login" in third["message"]
    assert any("https://octe.cuhk.edu.cn/a/login" in item for item in parser_inputs)

    async def check() -> CalendarEvent:
        async with factory() as session:
            event = await session.scalar(
                select(CalendarEvent).where(
                    CalendarEvent.title == "OCTE 教学评估"
                )
            )
            assert event is not None
            return event

    event = asyncio.run(check())
    assert "https://octe.cuhk.edu.cn/a/login" in (event.notes or "")


def test_calendar_create_asks_then_creates(api_factory, monkeypatch) -> None:
    """缺时间先追问，补充后创建；状态在会话里保留。"""
    client, sender, factory = api_factory
    tokens = register_user((client, sender), "cal3@example.com")
    headers = auth_headers(tokens)
    _bind(client, sender, headers, "cal3-box@example.com")
    new_start = _tomorrow_at(15).isoformat()
    calls = {"count": 0}

    async def fake_chat(_settings, messages):
        system = messages[0]["content"]
        if "日程 JSON 抽取器" not in system:
            return json.dumps(
                {"task": "calendar", "action": "create", "confidence": 1.0},
                ensure_ascii=False,
            )
        calls["count"] += 1
        if calls["count"] == 1:
            return json.dumps(
                {"events": [{"title": "组会", "start": "", "all_day": False}]},
                ensure_ascii=False,
            )
        return json.dumps(
            {
                "events": [
                    {
                        "title": "组会",
                        "start": new_start,
                        "all_day": False,
                    }
                ]
            },
            ensure_ascii=False,
        )

    monkeypatch.setattr(schedule_parser, "_default_chat", fake_chat)

    first = client.post(
        "/chat/command",
        json={"text": "提醒我明天组会"},
        headers=headers,
    ).json()
    assert first["task"] == "calendar"
    assert "几点" in first["message"]

    second = client.post(
        "/chat/command",
        json={"text": "下午3点"},
        headers=headers,
    ).json()
    assert second["task"] == "calendar"
    assert "已创建" in second["message"]
    assert "组会" in second["message"]

def test_calendar_query_groups_many_events(api_factory) -> None:
    """日程过多时按天分组，只展示摘要和剩余数量。"""
    client, sender, factory = api_factory
    tokens = register_user((client, sender), "cal-many@example.com")
    headers = auth_headers(tokens)
    _bind(client, sender, headers, "cal-many-box@example.com")
    tomorrow = _tomorrow_at(0)
    for hour in (9, 10, 11, 12):
        _seed_event(
            factory,
            "cal-many-box@example.com",
            f"明日事项{hour}",
            tomorrow.replace(hour=hour),
        )
    for hour in (9, 10, 11):
        _seed_event(
            factory,
            "cal-many-box@example.com",
            f"后天事项{hour}",
            (tomorrow + timedelta(days=1)).replace(hour=hour),
        )

    body = client.post(
        "/chat/command",
        json={"text": "未来 7 天日程"},
        headers=headers,
    ).json()
    assert body["task"] == "calendar"
    assert body["affected"] == 7
    assert "有 7 条日程" in body["message"]
    assert "明天" in body["message"]
    assert "还有" in body["message"]
    assert len(body["message"].splitlines()) <= 14


def test_calendar_query_day_of_month(api_factory) -> None:
    """“20号日程”按当月 20 号筛选，而不是未来 7 天。"""
    client, sender, factory = api_factory
    tokens = register_user((client, sender), "cal20@example.com")
    headers = auth_headers(tokens)
    _bind(client, sender, headers, "cal20-box@example.com")
    now = datetime.now(TZ)
    day = 20 if now.day <= 20 else 20
    target = now.replace(day=day, hour=15, minute=0, second=0, microsecond=0)
    if target < now:
        target = (now.replace(day=28) + timedelta(days=4)).replace(
            day=day, hour=15, minute=0, second=0, microsecond=0
        )
    _seed_event(factory, "cal20-box@example.com", "二十号会议", target)

    body = client.post(
        "/chat/command",
        json={"text": f"{target.month}月{day}号日程"},
        headers=headers,
    ).json()
    assert body["task"] == "calendar"
    assert body["affected"] == 1
    assert "二十号会议" in body["message"]


def test_context_delete_after_schedule_list(api_factory) -> None:
    """日程列表后说“删掉这个”要落到日程删除。"""
    client, sender, factory = api_factory
    tokens = register_user((client, sender), "cal-del-context@example.com")
    headers = auth_headers(tokens)
    _bind(client, sender, headers, "cal-del-context-box@example.com")
    event_id = _seed_event(
        factory, "cal-del-context-box@example.com", "组会", _tomorrow_at(15)
    )
    second_id = _seed_event(
        factory, "cal-del-context-box@example.com", "面试", _tomorrow_at(16)
    )

    first = client.post(
        "/chat/command",
        json={"text": "明天有什么日程"},
        headers=headers,
    ).json()
    session_id = first["session_id"]

    body = client.post(
        "/chat/command",
        json={"text": "删掉这个", "session_id": session_id},
        headers=headers,
    ).json()
    assert body["task"] == "calendar"
    assert body["needs_confirmation"] is True
    assert len(body["targets"]) == 1
    assert body["targets"][0]["id"] in {event_id, second_id}
