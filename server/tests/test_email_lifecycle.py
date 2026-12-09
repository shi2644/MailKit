"""邮件生命周期：自动归档、完成、软删除、待办与简报。"""

from __future__ import annotations

import asyncio
import json
from datetime import UTC, datetime

from shared.db.models import (
    ArchiveDigest,
    CalendarEvent,
    ChatMessage,
    Email,
    EmailAssessment,
    Notification,
    User,
)
from sqlalchemy import select

from app.services import archive_digest_service, schedule_parser
from tests.helpers import auth_headers, register_user
from tests.test_emails import _bind, _seed


async def _set_analysis(
    factory,
    email_id: str,
    *,
    status: str | None = None,
    times: list[dict] | None = None,
    guess_extra: dict | None = None,
) -> None:
    """给邮件写入研判 JSON，可选修改状态。"""
    async with factory() as session:
        email = await session.get(Email, email_id)
        assert email is not None
        if status:
            email.status = status
            if status == "archived":
                email.archived_at = datetime(2026, 12, 1, tzinfo=UTC)
        if times is not None:
            guess = {"summary": "测试摘要", "times": times}
            if guess_extra:
                guess.update(guess_extra)
            email.analysis_json = {"guess": guess}
            session.add(
                EmailAssessment(
                    email_id=email_id,
                    importance="important",
                    score=80,
                    confidence=0.9,
                    decision="push",
                    urgency="urgent",
                    urgency_score=0.9,
                    summary="测试摘要",
                    analysis_json=email.analysis_json,
                    assessed_at=datetime(2026, 12, 1, tzinfo=UTC),
                )
            )
        await session.commit()


def test_expired_pending_auto_archives(api_factory) -> None:
    """错过最后活动时间的待处理邮件，读取列表时自动归档。"""
    client, sender, factory = api_factory
    tokens = register_user((client, sender), "life1@example.com")
    headers = auth_headers(tokens)
    _bind(client, sender, headers, "life1-box@example.com")
    email_id = asyncio.run(_seed(factory, "life1-box@example.com"))
    asyncio.run(
        _set_analysis(
            factory,
            email_id,
            status="pending",
            times=[
                {
                    "start_date": "2020-01-01",
                    "start_time": "09:00",
                    "confidence": 0.95,
                }
            ],
        )
    )

    response = client.get("/emails", headers=headers)
    assert response.status_code == 200
    item = next(
        entry for entry in response.json()["items"] if entry["id"] == email_id
    )
    assert item["status"] == "archived"

    async def status() -> str | None:
        async with factory() as session:
            email = await session.get(Email, email_id)
            return email.status if email else None

    assert asyncio.run(status()) == "archived"


def test_complete_and_delete_actions(api_factory) -> None:
    """完成进入 handled；删除只是从当前用户收件箱移除。"""
    client, sender, factory = api_factory
    tokens = register_user((client, sender), "life2@example.com")
    headers = auth_headers(tokens)
    _bind(client, sender, headers, "life2-box@example.com")
    email_id = asyncio.run(_seed(factory, "life2-box@example.com"))

    completed = client.post(
        f"/emails/{email_id}/actions",
        json={"action": "complete"},
        headers=headers,
    )
    assert completed.json()["status"] == "handled"

    deleted = client.post(
        f"/emails/{email_id}/actions",
        json={"action": "delete"},
        headers=headers,
    )
    assert deleted.json()["status"] == "deleted"

    listing = client.get("/emails", headers=headers).json()
    assert all(item["id"] != email_id for item in listing["items"])


def test_todo_reports_missing_time(api_factory) -> None:
    """研判 JSON 没有日期时，待办返回 missing_time。"""
    client, sender, factory = api_factory
    tokens = register_user((client, sender), "life3@example.com")
    headers = auth_headers(tokens)
    _bind(client, sender, headers, "life3-box@example.com")
    email_id = asyncio.run(_seed(factory, "life3-box@example.com"))

    response = client.post(
        f"/emails/{email_id}/actions",
        json={"action": "todo"},
        headers=headers,
    )
    body = response.json()
    assert body["status"] == "pending"
    assert body["schedule_created"] is False
    assert body["missing_time"] is True


def test_todo_creates_schedule(api_factory) -> None:
    """有高置信度时间时，待办自动创建日程。"""
    client, sender, factory = api_factory
    tokens = register_user((client, sender), "life4@example.com")
    headers = auth_headers(tokens)
    _bind(client, sender, headers, "life4-box@example.com")
    email_id = asyncio.run(_seed(factory, "life4-box@example.com"))
    asyncio.run(
        _set_analysis(
            factory,
            email_id,
            times=[
                {
                    "start_date": "2099-01-01",
                    "start_time": "09:00",
                    "confidence": 0.95,
                }
            ],
        )
    )

    response = client.post(
        f"/emails/{email_id}/actions",
        json={"action": "todo"},
        headers=headers,
    )
    body = response.json()
    assert body["schedule_created"] is True
    assert body["missing_time"] is False

    async def count() -> int:
        async with factory() as session:
            return len(list(await session.scalars(select(CalendarEvent))))

    assert asyncio.run(count()) == 1


def test_digest_returns_latest_archive_digest(api_factory) -> None:
    """归档简报接口返回最近一次自动生成的增量快照。"""
    client, sender, factory = api_factory
    tokens = register_user((client, sender), "life5@example.com")
    headers = auth_headers(tokens)
    _bind(client, sender, headers, "life5-box@example.com")
    email_id = asyncio.run(_seed(factory, "life5-box@example.com"))
    asyncio.run(_set_analysis(factory, email_id, status="archived"))

    async def create_digest() -> str:
        async with factory() as session:
            email = await session.get(Email, email_id)
            user = await session.scalar(
                select(User).where(User.login_email == "life5@example.com")
            )
            assert email is not None and user is not None
            assert email.archived_at is not None
            digest = ArchiveDigest(
                user_id=user.id,
                title="归档简报｜12:00",
                summary="最新邮件已整理成简报",
                email_count=1,
                email_ids=[email_id],
                window_start=email.archived_at,
                window_end=datetime(2026, 12, 1, 10, tzinfo=UTC),
            )
            session.add(digest)
            email.archive_digested_at = datetime(2026, 12, 1, 12, tzinfo=UTC)
            await session.commit()
            return digest.id

    digest_id = asyncio.run(create_digest())
    response = client.get("/emails/digest", headers=headers)
    assert response.status_code == 200
    body = response.json()
    assert body["email_count"] == 1
    assert "最新邮件" in body["summary"]
    assert body["items"][0]["id"] == email_id

    detail = client.get(
        f"/emails/digest?digest_id={digest_id}", headers=headers
    )
    assert detail.status_code == 200
    assert detail.json()["id"] == digest_id

    history = client.get("/emails/digests", headers=headers).json()
    assert history["items"][0]["id"] == digest_id
    assert history["items"][0]["email_count"] == 1


def test_archive_digest_is_incremental(api_factory, monkeypatch) -> None:
    """同一封归档邮件只会进入一次简报。"""
    client, sender, factory = api_factory
    tokens = register_user((client, sender), "life5b@example.com")
    headers = auth_headers(tokens)
    _bind(client, sender, headers, "life5b-box@example.com")
    email_id = asyncio.run(_seed(factory, "life5b-box@example.com"))
    asyncio.run(_set_analysis(factory, email_id, status="archived"))

    async def fake_chat(settings, messages, **kwargs):
        return "归档邮件要点"

    monkeypatch.setattr(schedule_parser, "_default_chat", fake_chat)

    async def generate() -> tuple[object, object]:
        async with factory() as session:
            user = await session.scalar(
                select(User).where(User.login_email == "life5b@example.com")
            )
            assert user is not None
            now = datetime(2026, 12, 2, 12, tzinfo=UTC)
            first = await archive_digest_service.generate_for_user(
                session, user, slot=now, now=now
            )
            second = await archive_digest_service.generate_for_user(
                session, user, slot=now, now=now
            )
            return first, second

    first, second = asyncio.run(generate())
    assert first is not None
    assert second is None

    async def extras() -> tuple[int, int]:
        async with factory() as session:
            messages = list(
                await session.scalars(
                    select(ChatMessage).where(ChatMessage.task == "archive_digest")
                )
            )
            notifications = list(
                await session.scalars(
                    select(Notification).where(Notification.type == "archive_digest")
                )
            )
            return len(messages), len(notifications)

    assert asyncio.run(extras()) == (1, 1)


def test_chat_uses_client_time(api_factory, monkeypatch) -> None:
    """聊天解析“明天”时，使用手机传来的当前时间。"""
    client, sender, _ = api_factory
    tokens = register_user((client, sender), "life6@example.com")
    headers = auth_headers(tokens)
    captured: dict[str, str] = {}

    async def fake(settings, messages):
        captured["user"] = messages[-1]["content"]
        return json.dumps(
            {
                "intent": "create_schedule",
                "schedule_title": "开会",
                "schedule_start": "2026-12-04T15:00:00",
            },
            ensure_ascii=False,
        )

    monkeypatch.setattr(schedule_parser, "_default_chat", fake)
    response = client.post(
        "/chat/command",
        json={
            "text": "提醒我明天下午3点开会",
            "client_now": "2026-12-03T10:00:00Z",
            "timezone_offset_minutes": -480,
        },
        headers=headers,
    )
    assert response.status_code == 200
    assert response.json()["affected"] == 1
    assert "2026-12-03 18:00" in captured["user"]


def test_todo_schedule_has_kind_and_details(api_factory) -> None:
    """自动日程带类型、地点、链接和注意事项。"""
    client, sender, factory = api_factory
    tokens = register_user((client, sender), "life7@example.com")
    headers = auth_headers(tokens)
    _bind(client, sender, headers, "life7-box@example.com")
    email_id = asyncio.run(_seed(factory, "life7-box@example.com"))
    asyncio.run(
        _set_analysis(
            factory,
            email_id,
            times=[
                {
                    "type": "exam",
                    "start_date": "2099-01-01",
                    "start_time": "09:00",
                    "confidence": 0.95,
                    "raw": "考试时间：1 月 1 日 09:00",
                }
            ],
            guess_extra={
                "summary": "期末考试",
                "key_points": [
                    {
                        "subject": "考试",
                        "status": None,
                        "location": "A101 教室",
                        "materials": ["学生证"],
                        "fee": None,
                        "channel": None,
                        "links": [
                            {
                                "description": "考场安排",
                                "url": "https://example.com/exam",
                                "confidence": 0.95,
                            }
                        ],
                        "notes": [],
                        "confidence": 0.95,
                    }
                ],
                "precautions": ["携带：学生证"],
            },
        )
    )

    client.post(
        f"/emails/{email_id}/actions",
        json={"action": "todo"},
        headers=headers,
    )

    async def check() -> None:
        async with factory() as session:
            event = await session.scalar(
                select(CalendarEvent).where(
                    CalendarEvent.source_email_id == email_id
                )
            )
            assert event is not None
            assert event.kind == "exam"
            assert event.title.startswith("【考试】")
            assert event.location == "A101 教室"
            assert "https://example.com/exam" in (event.notes or "")
            assert "携带：学生证" in (event.notes or "")

    asyncio.run(check())


def test_schedule_and_email_status_are_linked(api_factory) -> None:
    """日程完成 → 邮件完成；邮件完成 → 日程完成。"""
    client, sender, factory = api_factory
    tokens = register_user((client, sender), "life8@example.com")
    headers = auth_headers(tokens)
    _bind(client, sender, headers, "life8-box@example.com")
    email_id = asyncio.run(_seed(factory, "life8-box@example.com"))
    asyncio.run(
        _set_analysis(
            factory,
            email_id,
            times=[
                {
                    "type": "event",
                    "start_date": "2099-01-01",
                    "start_time": "09:00",
                    "confidence": 0.95,
                }
            ],
        )
    )
    client.post(
        f"/emails/{email_id}/actions",
        json={"action": "todo"},
        headers=headers,
    )

    async def schedule_id() -> str:
        async with factory() as session:
            event = await session.scalar(
                select(CalendarEvent).where(
                    CalendarEvent.source_email_id == email_id
                )
            )
            assert event is not None
            return event.id

    sid = asyncio.run(schedule_id())
    done = client.patch(
        f"/schedules/{sid}", json={"done": True}, headers=headers
    )
    assert done.status_code == 200
    detail = client.get(f"/emails/{email_id}", headers=headers).json()
    assert detail["status"] == "handled"

    client.post(
        f"/emails/{email_id}/actions",
        json={"action": "restore"},
        headers=headers,
    )
    reopened = client.get("/schedules", headers=headers).json()["items"]
    assert reopened[0]["done"] is False
    assert reopened[0]["status"] == "confirmed"


def test_restore_archived_email_creates_schedule(api_factory) -> None:
    """已归档邮件恢复待处理时，自动补建日程。"""
    client, sender, factory = api_factory
    tokens = register_user((client, sender), "life9@example.com")
    headers = auth_headers(tokens)
    _bind(client, sender, headers, "life9-box@example.com")
    email_id = asyncio.run(_seed(factory, "life9-box@example.com"))
    asyncio.run(
        _set_analysis(
            factory,
            email_id,
            status="archived",
            times=[
                {
                    "type": "event",
                    "start_date": "2099-01-01",
                    "start_time": "09:00",
                    "confidence": 0.95,
                }
            ],
        )
    )

    response = client.post(
        f"/emails/{email_id}/actions",
        json={"action": "restore"},
        headers=headers,
    )
    assert response.json()["status"] == "pending"
    assert response.json()["schedule_created"] is True

    async def count() -> int:
        async with factory() as session:
            return len(
                list(
                    await session.scalars(
                        select(CalendarEvent).where(
                            CalendarEvent.source_email_id == email_id
                        )
                    )
                )
            )

    assert asyncio.run(count()) == 1


def test_archive_digest_slots_are_noon_and_eight_pm() -> None:
    """归档简报固定在北京时间 12:00 和 20:00。"""
    from zoneinfo import ZoneInfo

    tz = ZoneInfo("Asia/Shanghai")
    before_noon = datetime(2026, 12, 8, 3, 59, tzinfo=UTC)
    at_noon = datetime(2026, 12, 8, 4, 0, tzinfo=UTC)
    at_eight = datetime(2026, 12, 8, 12, 0, tzinfo=UTC)
    assert archive_digest_service.latest_slot(before_noon, tz) == datetime(
        2026, 12, 7, 12, 0, tzinfo=UTC
    )
    assert archive_digest_service.latest_slot(at_noon, tz) == at_noon
    assert archive_digest_service.latest_slot(at_eight, tz) == at_eight
