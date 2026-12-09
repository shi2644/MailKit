"""单次/周期订阅 CRUD 与 due 接口测试。"""

from __future__ import annotations

import asyncio
from datetime import UTC, datetime, timedelta

from pydantic import SecretStr
from shared.db.models import CalendarEvent, Mailbox, Notification, User
from sqlalchemy import select

from app.core.config import settings
from tests.helpers import auth_headers, register_user
from tests.test_emails import _bind

INTERNAL_HEADERS = {"X-Internal-Token": "internal-token"}


def _seed_event(factory, address: str) -> str:
    async def seed() -> str:
        async with factory() as session:
            mailbox = await session.scalar(
                select(Mailbox).where(Mailbox.address == address)
            )
            assert mailbox is not None
            now = datetime.now(UTC)
            event = CalendarEvent(
                user_id=mailbox.user_id,
                title="项目周会",
                start_at=now + timedelta(hours=1),
                end_at=now + timedelta(hours=2),
                all_day=False,
                status="confirmed",
                source="manual",
                urgency="week",
                kind="notice",
            )
            session.add(event)
            await session.commit()
            return event.id

    return asyncio.run(seed())


def test_event_and_recurring_subscriptions(api_factory, monkeypatch) -> None:
    client, sender, factory = api_factory
    tokens = register_user((client, sender), "sub1@example.com")
    headers = auth_headers(tokens)
    _bind(client, sender, headers, "sub1-box@example.com")
    event_id = _seed_event(factory, "sub1-box@example.com")

    event_sub = client.post(
        "/subscriptions",
        json={
            "kind": "event",
            "calendar_event_id": event_id,
            "lead_minutes": 30,
        },
        headers=headers,
    )
    assert event_sub.status_code == 200
    event_body = event_sub.json()
    assert event_body["kind"] == "event"
    assert event_body["title"] == "项目周会"
    assert event_body["lead_minutes"] == 30

    recurring = client.post(
        "/subscriptions",
        json={
            "kind": "recurring",
            "title": "喝水",
            "rrule": "daily",
            "time_of_day": "09:00",
            "lead_minutes": 0,
        },
        headers=headers,
    )
    assert recurring.status_code == 200
    recurring_body = recurring.json()
    assert recurring_body["next_run_at"] is not None

    disabled = client.patch(
        f"/subscriptions/{event_body['id']}",
        json={"enabled": False},
        headers=headers,
    )
    assert disabled.status_code == 200
    assert disabled.json()["enabled"] is False

    listed = client.get("/subscriptions", headers=headers).json()
    assert len(listed) == 2
    assert {item["kind"] for item in listed} == {"event", "recurring"}

    deleted = client.delete(
        f"/subscriptions/{recurring_body['id']}", headers=headers
    )
    assert deleted.status_code == 200

    monkeypatch.setattr(settings, "internal_api_token", SecretStr("internal-token"))

    async def seed_due() -> str:
        async with factory() as session:
            user = await session.scalar(select(User).where(User.login_email == "sub1@example.com"))
            assert user is not None
            notification = Notification(
                user_id=user.id,
                type="event_reminder",
                title="到期提醒",
                body="测试",
                scheduled_at=datetime.now(UTC) - timedelta(minutes=1),
                status="scheduled",
            )
            session.add(notification)
            await session.commit()
            return notification.id

    notification_id = asyncio.run(seed_due())
    due = client.post("/internal/reminders/due", headers=INTERNAL_HEADERS)
    assert due.status_code == 200
    assert any(item["id"] == notification_id for item in due.json())
