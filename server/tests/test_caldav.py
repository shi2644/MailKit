"""CalDAV 账户与同步测试；WebDAV 调用全部打桩。"""

from __future__ import annotations

import asyncio

from shared.db.models import CalendarCaldavAccount, CalendarEvent
from sqlalchemy import select

from app.core.config import settings
from app.services import caldav_service
from tests.helpers import auth_headers, register_user


def _stub_webdav(monkeypatch) -> None:
    """替换 Radicale 的 WebDAV 调用。"""

    async def ensure(username: str, password: str) -> None:
        return None

    async def rebuild(username: str, password: str, events) -> int:
        return len(events)

    monkeypatch.setattr(caldav_service, "_ensure_collection", ensure)
    monkeypatch.setattr(caldav_service, "_rebuild_collection", rebuild)


def test_caldav_account_created_and_stable(api_factory, tmp_path, monkeypatch) -> None:
    """首次获取生成账户并写入 htpasswd；再次获取密码不变。"""
    client, sender, _factory = api_factory
    tokens = register_user((client, sender), "caldav@example.com")
    headers = auth_headers(tokens)
    monkeypatch.setattr(
        settings, "caldav_htpasswd_path", str(tmp_path / "htpasswd")
    )
    _stub_webdav(monkeypatch)

    first = client.get("/calendar/caldav", headers=headers)
    assert first.status_code == 200
    data = first.json()
    assert data["username"].startswith("mc")
    assert data["password"]
    assert data["calendar_url"].endswith("/calendar.ics/")
    htpasswd = (tmp_path / "htpasswd").read_text(encoding="utf-8")
    assert f"{data['username']}:" in htpasswd

    second = client.get("/calendar/caldav", headers=headers)
    assert second.status_code == 200
    assert second.json()["password"] == data["password"]


def test_caldav_password_reset_changes_password(
    api_factory, tmp_path, monkeypatch
) -> None:
    """重置密码会生成新密码并只在 htpasswd 中保留一行。"""
    client, sender, _factory = api_factory
    tokens = register_user((client, sender), "caldav-reset@example.com")
    headers = auth_headers(tokens)
    monkeypatch.setattr(
        settings, "caldav_htpasswd_path", str(tmp_path / "htpasswd")
    )
    _stub_webdav(monkeypatch)

    original = client.get("/calendar/caldav", headers=headers).json()
    reset = client.post("/calendar/caldav/reset", headers=headers)
    assert reset.status_code == 200
    updated = reset.json()
    assert updated["username"] == original["username"]
    assert updated["password"] != original["password"]
    htpasswd = (tmp_path / "htpasswd").read_text(encoding="utf-8")
    lines = [
        line
        for line in htpasswd.splitlines()
        if line.startswith(f"{updated['username']}:")
    ]
    assert len(lines) == 1


def test_schedule_changes_push_to_caldav(api_factory, tmp_path, monkeypatch) -> None:
    """创建日程后会写入 CalDAV 集合，单条 ICS 含提醒。"""
    client, sender, factory = api_factory
    tokens = register_user((client, sender), "caldav-sync@example.com")
    headers = auth_headers(tokens)
    monkeypatch.setattr(
        settings, "caldav_htpasswd_path", str(tmp_path / "htpasswd")
    )
    _stub_webdav(monkeypatch)

    account = client.get("/calendar/caldav", headers=headers)
    assert account.status_code == 200

    created = client.post(
        "/schedules",
        json={
            "items": [
                {
                    "title": "CalDAV 同步测试",
                    "start": 1795687200,
                    "end": 1795690800,
                    "urgency": "soon",
                    "source": "manual",
                }
            ]
        },
        headers=headers,
    )
    assert created.status_code == 201

    async def check() -> None:
        async with factory() as session:
            events = list(await session.scalars(select(CalendarEvent)))
            accounts = list(await session.scalars(select(CalendarCaldavAccount)))
            assert len(events) == 1
            assert len(accounts) == 1
            ics = caldav_service.build_event_ics(events[0])
            assert "BEGIN:VCALENDAR" in ics
            assert "CalDAV 同步测试" in ics
            assert "BEGIN:VALARM" in ics

    asyncio.run(check())


def test_caldav_sync_without_account_is_noop(api_factory, monkeypatch) -> None:
    """未创建账户的用户不会触发任何 WebDAV 请求。"""
    client, sender, _factory = api_factory
    tokens = register_user((client, sender), "caldav-none@example.com")
    headers = auth_headers(tokens)

    calls = {"ensure": 0}

    async def ensure(username: str, password: str) -> None:
        calls["ensure"] += 1

    monkeypatch.setattr(caldav_service, "_ensure_collection", ensure)

    response = client.post("/calendar/caldav/sync", headers=headers)
    assert response.status_code == 200
    assert response.json()["synced"] == 0
    assert calls["ensure"] == 0
