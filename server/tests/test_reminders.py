"""提醒调度、投递确认、站内通知与偏好测试。"""

from __future__ import annotations

import asyncio
from datetime import UTC, datetime, timedelta

from pydantic import SecretStr
from shared.db.models import (
    CalendarEvent,
    ChatMessage,
    Email,
    EmailAssessment,
    Mailbox,
    Notification,
    User,
)
from sqlalchemy import select

from app.core.config import settings
from tests.helpers import auth_headers, register_user
from tests.test_emails import _bind

INTERNAL_HEADERS = {"X-Internal-Token": "internal-token"}


def _seed_due_event(factory, address: str) -> str:
    async def seed() -> str:
        async with factory() as session:
            mailbox = await session.scalar(
                select(Mailbox).where(Mailbox.address == address)
            )
            assert mailbox is not None
            user = await session.get(User, mailbox.user_id)
            assert user is not None
            user.wechat_mp_openid = "mp-openid-reminder"
            now = datetime.now(UTC)
            event = CalendarEvent(
                user_id=user.id,
                title="临时组会",
                start_at=now + timedelta(minutes=5),
                end_at=now + timedelta(minutes=35),
                all_day=False,
                status="active",
                source="manual",
                urgency="later",
                kind="notice",
            )
            session.add(event)
            await session.commit()
            return event.id

    return asyncio.run(seed())


def test_tick_creates_and_delivers_due_reminder(api_factory, monkeypatch) -> None:
    """tick 生成到期提醒，返回服务号 openid；ack 后标记已发送。"""
    client, sender, factory = api_factory
    tokens = register_user((client, sender), "rem1@example.com")
    headers = auth_headers(tokens)
    _bind(client, sender, headers, "rem1-box@example.com")
    event_id = _seed_due_event(factory, "rem1-box@example.com")
    monkeypatch.setattr(settings, "internal_api_token", SecretStr("internal-token"))

    tick = client.post("/internal/reminders/tick", headers=INTERNAL_HEADERS)
    assert tick.status_code == 200
    due = tick.json()
    assert due
    assert due[0]["mp_openid"] == "mp-openid-reminder"
    assert due[0]["title"] == "日程提醒：临时组会"
    notification_id = due[0]["id"]

    ack = client.post(
        f"/internal/notifications/{notification_id}/ack",
        json={"status": "sent"},
        headers=INTERNAL_HEADERS,
    )
    assert ack.status_code == 200

    notifications = client.get("/notifications", headers=headers).json()
    assert any(item["id"] == notification_id for item in notifications)
    assert any(item["status"] == "sent" for item in notifications)

    async def check() -> str:
        async with factory() as session:
            notification = await session.get(Notification, notification_id)
            assert notification is not None
            return notification.status

    assert asyncio.run(check()) == "sent"
    assert event_id


def test_deferred_ack_keeps_notification_scheduled(api_factory, monkeypatch) -> None:
    """服务号额度不足时保留通知并安排下一次重试。"""
    client, sender, factory = api_factory
    tokens = register_user((client, sender), "rem1b@example.com")
    headers = auth_headers(tokens)
    _bind(client, sender, headers, "rem1b-box@example.com")
    event_id = _seed_due_event(factory, "rem1b-box@example.com")
    monkeypatch.setattr(settings, "internal_api_token", SecretStr("internal-token"))

    due = client.post("/internal/reminders/tick", headers=INTERNAL_HEADERS).json()
    notification_id = due[0]["id"]
    ack = client.post(
        f"/internal/notifications/{notification_id}/ack",
        json={"status": "deferred", "reason": "quota"},
        headers=INTERNAL_HEADERS,
    )
    assert ack.status_code == 200

    async def check() -> tuple[str, int, datetime | None]:
        async with factory() as session:
            notification = await session.get(Notification, notification_id)
            assert notification is not None
            return (
                notification.status,
                notification.retry_count,
                notification.next_attempt_at,
            )

    status, retry_count, next_attempt_at = asyncio.run(check())
    assert status == "scheduled"
    assert retry_count == 1
    assert next_attempt_at is not None
    assert event_id


def test_reminder_settings_roundtrip(api_factory) -> None:
    """提醒偏好保存后能读回。"""
    client, sender, _ = api_factory
    tokens = register_user((client, sender), "rem2@example.com")
    headers = auth_headers(tokens)

    default = client.get("/reminders/settings", headers=headers).json()
    assert default["morning"] == "08:00"
    assert default["evening"] == "21:00"

    response = client.put(
        "/reminders/settings",
        json={
            "enabled": True,
            "morning": "07:30",
            "evening": "22:00",
            "leads": {
                "urgent": [4320, 1440, 60],
                "important": [1440, 30],
                "normal": [5],
            },
        },
        headers=headers,
    )
    assert response.status_code == 200
    saved = client.get("/reminders/settings", headers=headers).json()
    assert saved["morning"] == "07:30"
    assert saved["evening"] == "22:00"
    assert saved["leads"]["normal"] == [5]

async def _seed_push_email(
    factory,
    address: str,
    *,
    importance: str = "important",
    topics: list[str] | None = None,
) -> str:
    async with factory() as session:
        mailbox = await session.scalar(
            select(Mailbox).where(Mailbox.address == address)
        )
        assert mailbox is not None
        user = await session.get(User, mailbox.user_id)
        assert user is not None
        user.wechat_mp_openid = user.wechat_mp_openid or "mp-openid-push"
        now = datetime.now(UTC)
        email = Email(
            mailbox_id=mailbox.id,
            provider_message_id=f"<push-{importance}@example.com>",
            subject="机器学习作业提醒",
            sender_name="课程老师",
            sender_address="teacher@example.com",
            snippet="作业即将截止",
            received_at=now,
            status="pending",
            is_read_in_provider=False,
        )
        session.add(email)
        await session.flush()
        session.add(
            EmailAssessment(
                email_id=email.id,
                importance=importance,
                score=85 if importance == "important" else 55,
                confidence=0.9,
                decision="push" if importance == "important" else "digest",
                urgency="later",
                urgency_score=0.0,
                topics=topics or [],
                summary="机器学习作业即将截止",
                assessed_at=now,
            )
        )
        await session.commit()
        return email.id


def test_tick_pushes_important_email_and_chat(api_factory, monkeypatch) -> None:
    """新重要邮件进入服务号队列，同时写入聊天助手，且不重复。"""
    client, sender, factory = api_factory
    tokens = register_user((client, sender), "push1@example.com")
    headers = auth_headers(tokens)
    _bind(client, sender, headers, "push1-box@example.com")
    email_id = asyncio.run(_seed_push_email(factory, "push1-box@example.com"))
    monkeypatch.setattr(settings, "internal_api_token", SecretStr("internal-token"))

    due = client.post("/internal/reminders/tick", headers=INTERNAL_HEADERS).json()
    assert any(item["type"] == "important_email" for item in due)
    assert any(item["mp_openid"] == "mp-openid-push" for item in due)

    async def counts() -> tuple[int, int]:
        async with factory() as session:
            notes = list(
                await session.scalars(
                    select(Notification).where(
                        Notification.email_id == email_id,
                        Notification.type == "important_email",
                    )
                )
            )
            chats = list(
                await session.scalars(
                    select(ChatMessage).where(ChatMessage.task == "email_push")
                )
            )
            return len(notes), len(chats)

    assert asyncio.run(counts()) == (1, 1)
    client.post("/internal/reminders/tick", headers=INTERNAL_HEADERS)
    assert asyncio.run(counts()) == (1, 1)


def test_tick_pushes_ai_recommended_email(api_factory, monkeypatch) -> None:
    """画像匹配的普通邮件进入 AI 推荐推送。"""
    client, sender, factory = api_factory
    tokens = register_user((client, sender), "push2@example.com")
    headers = auth_headers(tokens)
    _bind(client, sender, headers, "push2-box@example.com")
    client.patch(
        "/profile",
        json={
            "identity_type": "student",
            "topics": [{"code": "campus", "weight": 8}],
        },
        headers=headers,
    )
    email_id = asyncio.run(
        _seed_push_email(
            factory,
            "push2-box@example.com",
            importance="normal",
            topics=["campus"],
        )
    )
    monkeypatch.setattr(settings, "internal_api_token", SecretStr("internal-token"))

    due = client.post("/internal/reminders/tick", headers=INTERNAL_HEADERS).json()
    assert any(item["type"] == "recommend_email" for item in due)

    async def count() -> int:
        async with factory() as session:
            return len(
                list(
                    await session.scalars(
                        select(Notification).where(
                            Notification.email_id == email_id,
                            Notification.type == "recommend_email",
                        )
                    )
                )
            )

    assert asyncio.run(count()) == 1
