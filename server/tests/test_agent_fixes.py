"""评测修复的回归测试：订阅、相对改期、邮件引用与检索清洗。"""

from __future__ import annotations

import asyncio
import json
from datetime import UTC, datetime, timedelta
from zoneinfo import ZoneInfo

from shared.db.models import CalendarEvent, Mailbox
from sqlalchemy import select

from app.services import schedule_parser
from app.services.email_search import parse_email_query
from tests.helpers import auth_headers, register_user
from tests.test_emails import _bind

TZ = ZoneInfo("Asia/Shanghai")


def _fake_subscription_agent(monkeypatch, payload: dict[str, object]) -> None:
    async def fake(_settings, messages, **_kwargs):
        system = messages[0]["content"]
        if "提醒订阅解析器" in system:
            return json.dumps(payload, ensure_ascii=False)
        return json.dumps(
            {"task": "subscription", "action": "none", "confidence": 1.0},
            ensure_ascii=False,
        )

    monkeypatch.setattr(schedule_parser, "_default_chat", fake)


def test_email_query_cleaning_and_negative_filters() -> None:
    now = datetime(2026, 12, 6, 12, tzinfo=TZ).isoformat()
    cases = {
        "查找奖学金相关邮件": ("奖学金", ""),
        "帮我找张老师发的组会邮件": ("组会", "张老师"),
        "找一下关于缴费的邮件": ("缴费", ""),
        "找一下来自HR的邮件": ("", "HR"),
        "再帮我找一下教务处发的邮件": ("", "教务处"),
    }
    for text, (keyword, sender) in cases.items():
        query = parse_email_query(
            text, "", client_now=now, timezone_offset_minutes=-480
        )
        assert query.keyword == keyword, text
        assert query.sender == sender, text

    query = parse_email_query(
        "找一下没有附件的未读邮件",
        "",
        client_now=now,
        timezone_offset_minutes=-480,
    )
    assert query.unread and query.no_attachments and not query.attachments

    query = parse_email_query(
        "找一下最新的邮件", "", client_now=now, timezone_offset_minutes=-480
    )
    assert query.keyword == ""


def test_subscription_enable_and_list(api_factory, monkeypatch) -> None:
    client, sender, _ = api_factory
    tokens = register_user((client, sender), "sub1@example.com")
    headers = auth_headers(tokens)
    _fake_subscription_agent(monkeypatch, {"action": "enable"})

    response = client.post(
        "/chat/command", json={"text": "开启日程提醒"}, headers=headers
    )
    body = response.json()
    assert body["task"] == "subscription"
    assert "开启" in body["message"]
    settings = client.get("/reminders/settings", headers=headers).json()
    assert settings["enabled"] is True

    _fake_subscription_agent(monkeypatch, {"action": "list"})
    response = client.post(
        "/chat/command", json={"text": "查看我的订阅"}, headers=headers
    )
    assert response.json()["task"] == "subscription"
    assert "订阅" in response.json()["message"]


def test_subscription_recurring_asks_then_creates(api_factory, monkeypatch) -> None:
    client, sender, _ = api_factory
    tokens = register_user((client, sender), "sub2@example.com")
    headers = auth_headers(tokens)
    _fake_subscription_agent(monkeypatch, {"action": "none"})

    first = client.post(
        "/chat/command", json={"text": "提醒我喝水"}, headers=headers
    ).json()
    assert first["task"] == "subscription"
    assert "几点" in first["message"]

    second = client.post(
        "/chat/command", json={"text": "下午3点"}, headers=headers
    ).json()
    assert second["task"] == "subscription"
    assert "已创建" in second["message"]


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


def test_calendar_relative_update(api_factory, monkeypatch) -> None:
    client, sender, factory = api_factory
    tokens = register_user((client, sender), "rel1@example.com")
    headers = auth_headers(tokens)
    _bind(client, sender, headers, "rel1-box@example.com")
    start = datetime.now(TZ).replace(
        hour=15, minute=0, second=0, microsecond=0
    ) + timedelta(days=1)
    event_id = _seed_event(factory, "rel1-box@example.com", "项目周会", start)

    async def fake(_settings, _messages, **_kwargs):
        return json.dumps({"events": []}, ensure_ascii=False)

    monkeypatch.setattr(schedule_parser, "_default_chat", fake)
    body = client.post(
        "/chat/command",
        json={"text": "把项目周会推迟一小时"},
        headers=headers,
    ).json()
    assert body["task"] == "calendar"
    assert "16:00" in body["message"]

    async def read() -> datetime:
        async with factory() as session:
            event = await session.get(CalendarEvent, event_id)
            assert event is not None
            return event.start_at

    value = asyncio.run(read())
    if value.tzinfo is None:
        value = value.replace(tzinfo=UTC)
    assert value.astimezone(TZ).hour == 16


def test_calendar_meeting_without_clock_asks(api_factory, monkeypatch) -> None:
    client, sender, _ = api_factory
    tokens = register_user((client, sender), "ask1@example.com")
    headers = auth_headers(tokens)

    async def fake(_settings, _messages, **_kwargs):
        return json.dumps(
            {
                "events": [
                    {
                        "title": "开会",
                        "start": "2026-12-09T09:00:00+08:00",
                        "all_day": False,
                    }
                ]
            },
            ensure_ascii=False,
        )

    monkeypatch.setattr(schedule_parser, "_default_chat", fake)
    body = client.post(
        "/chat/command",
        json={"text": "提醒我下周三开会"},
        headers=headers,
    ).json()
    assert body["task"] == "calendar"
    assert "几点" in body["message"]
    assert body["targets"] == []
