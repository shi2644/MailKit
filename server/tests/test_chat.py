"""聊天助手（自然语言 CRUD）接口测试；mock LLM 意图解析。"""

from __future__ import annotations

import asyncio
import json
from datetime import UTC, datetime

from shared.db.models import CalendarEvent, Mailbox
from sqlalchemy import select

from app.services import schedule_parser
from tests.helpers import auth_headers, register_user
from tests.test_emails import _bind, _seed


def _fake_chat(monkeypatch, intent: str, **extra):
    async def fake(settings, messages):
        return json.dumps({"intent": intent, **extra}, ensure_ascii=False)

    monkeypatch.setattr(schedule_parser, "_default_chat", fake)


async def _seed_schedule(factory, address: str, title: str) -> str:
    async with factory() as session:
        mailbox = await session.scalar(
            select(Mailbox).where(Mailbox.address == address)
        )
        assert mailbox is not None
        event = CalendarEvent(
            user_id=mailbox.user_id,
            title=title,
            start_at=datetime(2026, 12, 5, 15, 0, tzinfo=UTC),
            end_at=datetime(2026, 12, 5, 15, 30, tzinfo=UTC),
            all_day=False,
            source="manual",
        )
        session.add(event)
        await session.commit()
        return event.id


def test_chat_requires_login(api) -> None:
    client, _ = api
    assert (
        client.post("/chat/command", json={"text": "归档"}).status_code == 401
    )


def test_chat_archive_email(api_factory, monkeypatch) -> None:
    """归档邮件：LLM 解析出关键词并直接执行。"""
    client, sender, factory = api_factory
    tokens = register_user((client, sender), "chat@example.com")
    headers = auth_headers(tokens)
    _bind(client, sender, headers, "chat-box@example.com")
    _seed_result = asyncio.run(_seed(factory, "chat-box@example.com"))
    _fake_chat(monkeypatch, "archive_email", keyword="最新")

    response = client.post(
        "/chat/command", json={"text": "归档最新邮件"}, headers=headers
    )
    assert response.status_code == 200
    body = response.json()
    assert body["intent"] == "archive_email"
    assert body["affected"] == 1
    assert body["targets"][0]["type"] == "email"
    assert body["targets"][0]["id"] == _seed_result


def test_chat_no_match_email(api_factory, monkeypatch) -> None:
    """没有匹配邮件时给出明确提示。"""
    client, sender, factory = api_factory
    tokens = register_user((client, sender), "chat2@example.com")
    headers = auth_headers(tokens)
    _bind(client, sender, headers, "chat2-box@example.com")
    asyncio.run(_seed(factory, "chat2-box@example.com"))
    _fake_chat(monkeypatch, "archive_email", keyword="不存在的关键词")

    response = client.post(
        "/chat/command", json={"text": "归档不存在的关键词"}, headers=headers
    )
    body = response.json()
    assert body["affected"] == 0
    assert "没找到" in body["message"]


def test_chat_create_schedule(api_factory, monkeypatch) -> None:
    """建日程：解析标题与时间并落库。"""
    client, sender, factory = api_factory
    tokens = register_user((client, sender), "chat3@example.com")
    headers = auth_headers(tokens)
    _bind(client, sender, headers, "chat3-box@example.com")
    _fake_chat(
        monkeypatch,
        "create_schedule",
        schedule_title="组会",
        schedule_start="2026-12-05T15:00:00",
        schedule_all_day=False,
    )

    response = client.post(
        "/chat/command", json={"text": "提醒我 明天下午3点 组会"}, headers=headers
    )
    assert response.status_code == 200
    body = response.json()
    assert body["intent"] == "create_schedule"
    assert body["affected"] == 1
    assert body["targets"][0]["title"] == "组会"


def test_chat_delete_schedule_requires_confirmation(
    api_factory, monkeypatch
) -> None:
    """删除日程：首次返回影响对象与二次确认标记，不执行。"""
    client, sender, factory = api_factory
    tokens = register_user((client, sender), "chat4@example.com")
    headers = auth_headers(tokens)
    _bind(client, sender, headers, "chat4-box@example.com")
    schedule_id = asyncio.run(
        _seed_schedule(factory, "chat4-box@example.com", "项目周会")
    )
    _fake_chat(monkeypatch, "delete_schedule", keyword="项目周会")

    response = client.post(
        "/chat/command", json={"text": "删除日程项目周会"}, headers=headers
    )
    body = response.json()
    assert body["needs_confirmation"] is True
    assert body["targets"][0]["id"] == schedule_id

    async def still_exists() -> bool:
        async with factory() as session:
            event = await session.get(CalendarEvent, schedule_id)
            return event is not None

    assert asyncio.run(still_exists()) is True


def test_chat_delete_schedule_confirmed(api_factory, monkeypatch) -> None:
    """确认后删除日程。"""
    client, sender, factory = api_factory
    tokens = register_user((client, sender), "chat5@example.com")
    headers = auth_headers(tokens)
    _bind(client, sender, headers, "chat5-box@example.com")
    schedule_id = asyncio.run(
        _seed_schedule(factory, "chat5-box@example.com", "项目周会")
    )
    _fake_chat(monkeypatch, "delete_schedule", keyword="项目周会")

    response = client.post(
        "/chat/command",
        json={"text": "删除日程项目周会", "confirm": True},
        headers=headers,
    )
    body = response.json()
    assert body["affected"] == 1

    async def gone() -> bool:
        async with factory() as session:
            return await session.get(CalendarEvent, schedule_id) is None

    assert asyncio.run(gone()) is True
