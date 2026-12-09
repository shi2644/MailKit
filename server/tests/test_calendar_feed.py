"""日历订阅接口测试。"""

from __future__ import annotations

from typing import Any

from fastapi.testclient import TestClient

from tests.helpers import auth_headers, register_user


def _events() -> list[dict[str, Any]]:
    """构造两条日程快照。"""
    return [
        {
            "uid": "s1",
            "title": "项目评审会议",
            "start": 1795000000,
            "end": 1795003600,
            "description": "来自邮件",
        },
        {
            "uid": "s2",
            "title": "回复导师邮件",
            "start": 1795010000,
            "end": 1795011800,
            "description": "",
        },
    ]


def test_sync_feed_returns_ics_url(api: tuple[TestClient, Any]) -> None:
    """同步后应返回可公开访问的订阅地址。"""
    tokens = register_user(api, "user@example.com")
    client, _ = api

    response = client.post(
        "/calendar/feed",
        headers=auth_headers(tokens),
        json={"events": _events()},
    )

    assert response.status_code == 200
    body = response.json()
    assert body["url"].endswith(f"/calendar/feed/{body['token']}.ics")


def test_feed_serves_ics_without_auth(api: tuple[TestClient, Any]) -> None:
    """订阅地址应无需登录即可读取，并包含全部事件。"""
    tokens = register_user(api, "user@example.com")
    client, _ = api
    created = client.post(
        "/calendar/feed",
        headers=auth_headers(tokens),
        json={"events": _events()},
    ).json()

    response = client.get(f"/calendar/feed/{created['token']}.ics")

    assert response.status_code == 200
    assert "text/calendar" in response.headers["content-type"]
    text = response.text
    assert "BEGIN:VCALENDAR" in text
    assert "SUMMARY:项目评审会议" in text
    assert "SUMMARY:回复导师邮件" in text
    assert text.count("BEGIN:VEVENT") == 2
    assert "TRIGGER:-PT10M" in text


def test_feed_token_is_stable_between_syncs(api: tuple[TestClient, Any]) -> None:
    """重复同步复用同一订阅地址，避免用户重复订阅。"""
    tokens = register_user(api, "user@example.com")
    client, _ = api
    first = client.post(
        "/calendar/feed", headers=auth_headers(tokens), json={"events": _events()}
    ).json()
    second = client.post(
        "/calendar/feed",
        headers=auth_headers(tokens),
        json={"events": _events()[:1]},
    ).json()

    assert first["token"] == second["token"]

    text = client.get(f"/calendar/feed/{second['token']}.ics").text
    assert text.count("BEGIN:VEVENT") == 1


def test_feed_respects_alarm_minutes(api: tuple[TestClient, Any]) -> None:
    """每条日程按 alarm_minutes 设置提醒；0 表示不提醒。"""
    tokens = register_user(api, "user@example.com")
    client, _ = api
    events = _events()
    events[0]["alarm_minutes"] = 30
    events[1]["alarm_minutes"] = 0
    created = client.post(
        "/calendar/feed",
        headers=auth_headers(tokens),
        json={"events": events},
    ).json()

    text = client.get(f"/calendar/feed/{created['token']}.ics").text

    assert "-PT30M" in text
    assert "-PT10M" not in text
    assert text.count("BEGIN:VALARM") == 1


def test_feed_supports_multiple_alarms(api: tuple[TestClient, Any]) -> None:
    """alarms 列表应为同一事件生成多条提醒。"""
    tokens = register_user(api, "user@example.com")
    client, _ = api
    events = _events()[:1]
    events[0]["alarms"] = [1440, 30]
    created = client.post(
        "/calendar/feed",
        headers=auth_headers(tokens),
        json={"events": events},
    ).json()

    text = client.get(f"/calendar/feed/{created['token']}.ics").text

    assert "-PT1440M" in text
    assert "-PT30M" in text
    assert text.count("BEGIN:VALARM") == 2


def test_feed_requires_login(api: tuple[TestClient, Any]) -> None:
    """未登录不能同步订阅源。"""
    client, _ = api

    response = client.post("/calendar/feed", json={"events": []})

    assert response.status_code == 401


def test_unknown_token_returns_404(api: tuple[TestClient, Any]) -> None:
    """未知 token 应返回 404。"""
    client, _ = api

    response = client.get("/calendar/feed/unknown.ics")

    assert response.status_code == 404
