"""邮件时效性：未截止活动优先、已截止过滤与时间范围识别。"""

from __future__ import annotations

import asyncio
from datetime import UTC, datetime, timedelta
from zoneinfo import ZoneInfo

from shared.db.models import Email, Mailbox
from sqlalchemy import select

from app.services import email_time_scope
from tests.helpers import auth_headers, register_user
from tests.test_emails import _bind

TZ = ZoneInfo("Asia/Shanghai")


def _time_payload(day: str, time_type: str = "registration") -> dict:
    return {
        "kind": "point",
        "type": time_type,
        "start_date": day,
        "start_time": "23:59",
        "end_date": None,
        "end_time": None,
        "raw": "报名截止时间：测试",
        "confidence": 0.9,
    }


def _seed_music_emails(factory, address: str) -> tuple[str, str]:
    """一封还能报名、一封已截止，主题都含“音乐”。"""

    async def seed() -> tuple[str, str]:
        async with factory() as session:
            mailbox = await session.scalar(select(Mailbox).where(Mailbox.address == address))
            assert mailbox is not None
            now = datetime.now(TZ)
            opened = Email(
                mailbox_id=mailbox.id,
                provider_message_id="<music-open@example.com>",
                subject="冬日音乐会",
                sender_name="校园文化中心",
                sender_address="music@example.com",
                snippet="冬日音乐会报名中",
                received_at=now.astimezone(UTC),
                body_text="冬日音乐会报名中",
                analysis_json={
                    "guess": {
                        "times": [_time_payload((now + timedelta(days=7)).strftime("%Y-%m-%d"))]
                    }
                },
            )
            expired = Email(
                mailbox_id=mailbox.id,
                provider_message_id="<music-expired@example.com>",
                subject="上周音乐会",
                sender_name="校园文化中心",
                sender_address="music@example.com",
                snippet="音乐会报名已截止",
                received_at=(now - timedelta(days=10)).astimezone(UTC),
                body_text="音乐会报名已截止",
                analysis_json={
                    "guess": {
                        "times": [_time_payload((now - timedelta(days=3)).strftime("%Y-%m-%d"))]
                    }
                },
            )
            session.add_all([opened, expired])
            await session.commit()
            return opened.id, expired.id

    return asyncio.run(seed())


def test_time_info_open_and_expired() -> None:
    now = datetime(2026, 12, 7, 10, 0, tzinfo=TZ)
    opened = Email(
        mailbox_id="m",
        provider_message_id="p1",
        received_at=now,
        analysis_json={
            "guess": {"times": [_time_payload((now + timedelta(days=3)).strftime("%Y-%m-%d"))]}
        },
    )
    expired = Email(
        mailbox_id="m",
        provider_message_id="p2",
        received_at=now,
        analysis_json={
            "guess": {"times": [_time_payload((now - timedelta(days=3)).strftime("%Y-%m-%d"))]}
        },
    )
    assert email_time_scope.time_info(opened, now).status == "open"
    assert "报名截止" in email_time_scope.time_info(opened, now).label
    assert email_time_scope.time_info(expired, now).status == "expired"


def test_activity_want_uses_upcoming_window() -> None:
    now = datetime(2026, 12, 7, 10, 0, tzinfo=TZ)
    intent = email_time_scope.parse_time_intent("我最近想听音乐了", now)
    assert intent.mode == "open"
    assert intent.start == now
    assert intent.end == now + timedelta(days=30)

    weekend = email_time_scope.parse_time_intent("这周末想去看演出", now)
    assert weekend.mode == "open"
    assert weekend.label == "这周末"

    expired = email_time_scope.parse_time_intent("看已截止的音乐会", now)
    assert expired.mode == "expired"


def test_recommend_music_skips_expired(api_factory) -> None:
    client, sender, factory = api_factory
    tokens = register_user((client, sender), "time-rec@example.com")
    headers = auth_headers(tokens)
    _bind(client, sender, headers, "time-rec-box@example.com")
    opened_id, expired_id = _seed_music_emails(factory, "time-rec-box@example.com")

    body = client.post(
        "/chat/command",
        json={"text": "我最近想听音乐了"},
        headers=headers,
    ).json()
    assert body["task"] == "recommend"
    assert body["affected"] == 1
    assert body["targets"][0]["id"] == opened_id
    assert expired_id not in [target["id"] for target in body["targets"]]
    assert "冬日音乐会" in body["message"]
    assert "上周音乐会" not in body["message"]
    assert "报名截止" in body["message"]


def test_email_search_filters_expired_and_can_show_them(api_factory) -> None:
    client, sender, factory = api_factory
    tokens = register_user((client, sender), "time-search@example.com")
    headers = auth_headers(tokens)
    _bind(client, sender, headers, "time-search-box@example.com")
    opened_id, expired_id = _seed_music_emails(factory, "time-search-box@example.com")

    active = client.post(
        "/chat/command",
        json={"text": "有还来得及的音乐邮件吗"},
        headers=headers,
    ).json()
    assert active["task"] == "email"
    assert active["affected"] == 1
    assert active["targets"][0]["id"] == opened_id
    assert "已排除截止/结束" in active["message"]
    assert "上周音乐会" not in active["message"]

    expired = client.post(
        "/chat/command",
        json={"text": "有已截止的音乐邮件吗"},
        headers=headers,
    ).json()
    assert expired["task"] == "email"
    assert expired["affected"] == 1
    assert expired["targets"][0]["id"] == expired_id
    assert "均为已截止/结束" in expired["message"]


def test_generic_activity_recommendation_keeps_open_events(api_factory) -> None:
    """“推荐最近活动”没有具体关键词时，也要能看到还开放的活动。"""
    client, sender, factory = api_factory
    tokens = register_user((client, sender), "generic-event@example.com")
    headers = auth_headers(tokens)
    _bind(client, sender, headers, "generic-event-box@example.com")
    client.patch(
        "/profile",
        json={
            "identity_type": "student",
            "topics": [{"code": "campus", "weight": 5}],
        },
        headers=headers,
    )

    async def seed() -> str:
        async with factory() as session:
            mailbox = await session.scalar(
                select(Mailbox).where(Mailbox.address == "generic-event-box@example.com")
            )
            assert mailbox is not None
            now = datetime.now(TZ)
            day = (now + timedelta(days=7)).strftime("%Y-%m-%d")
            email = Email(
                mailbox_id=mailbox.id,
                provider_message_id="<generic-event@example.com>",
                subject="SSE Winter Cheer 冬日嘉年华",
                sender_name="School of Science and Engineering",
                sender_address="sse@example.com",
                snippet="扫码签到领取礼盒",
                received_at=now.astimezone(UTC),
                status="archived",
                body_text="SSE Winter Cheer 冬日嘉年华",
                analysis_json={
                    "guess": {
                        "is_event": True,
                        "interest_points": {
                            "category": "其他",
                            "tags": ["校园活动"],
                        },
                        "times": [
                            {
                                "kind": "range",
                                "type": "event",
                                "start_date": day,
                                "start_time": "12:00",
                                "end_date": day,
                                "end_time": "17:00",
                                "raw": "活动时间：SSE Winter Cheer",
                                "confidence": 0.95,
                            }
                        ],
                    }
                },
            )
            session.add(email)
            await session.commit()
            return email.id

    event_id = asyncio.run(seed())
    body = client.post(
        "/chat/command",
        json={"text": "推荐最近可以参加的活动"},
        headers=headers,
    ).json()
    assert body["task"] == "recommend", body
    assert body["affected"] >= 1, body
    assert body["targets"][0]["id"] == event_id, body
    assert "SSE Winter Cheer" in body["message"]
