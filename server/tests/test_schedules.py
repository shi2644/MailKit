"""日程接口测试。"""

from __future__ import annotations

import json
from datetime import UTC, datetime
from typing import Any

from fastapi.testclient import TestClient

from app.services import schedule_parser
from tests.helpers import auth_headers, register_user


def _epoch(day: int, hour: int, minute: int = 0) -> int:
    """2026-11 月某天的 UTC 秒级时间戳。"""
    return int(datetime(2026, 11, day, hour, minute, tzinfo=UTC).timestamp())


def _items() -> list[dict[str, Any]]:
    """构造两条待创建日程。"""
    return [
        {
            "title": "项目评审会议",
            "start": _epoch(19, 1, 30),
            "end": _epoch(19, 2, 30),
            "urgency": "urgent",
        },
        {
            "title": "健身 45 分钟",
            "start": _epoch(18, 10, 0),
            "urgency": "week",
        },
    ]


def _create(api: tuple[TestClient, Any], headers: dict[str, str]) -> Any:
    client, _ = api
    return client.post("/schedules", headers=headers, json={"items": _items()})


def test_schedules_require_login(api: tuple[TestClient, Any]) -> None:
    """未登录不能访问日程接口。"""
    client, _ = api

    assert client.get("/schedules").status_code == 401
    assert client.post("/schedules", json={"items": _items()}).status_code == 401


def test_create_and_list_schedules(api: tuple[TestClient, Any]) -> None:
    """批量创建后可按开始时间升序列出；未给结束时间时默认 30 分钟。"""
    tokens = register_user(api, "user@example.com")
    client, _ = api
    headers = auth_headers(tokens)

    response = _create(api, headers)

    assert response.status_code == 201
    created = response.json()["items"]
    assert len(created) == 2
    assert all(item["done"] is False for item in created)
    assert all(item["status"] == "confirmed" for item in created)
    assert created[0]["source"] == "manual"

    scheduled = next(item for item in created if item["title"] == "健身 45 分钟")
    assert scheduled["end"] - scheduled["start"] == 30 * 60

    listed = client.get("/schedules", headers=headers)
    assert listed.status_code == 200
    items = listed.json()["items"]
    assert [item["title"] for item in items] == ["健身 45 分钟", "项目评审会议"]


def test_toggle_done_sets_completed_at(api: tuple[TestClient, Any]) -> None:
    """标记完成写入 completed_at；取消完成时清空。"""
    tokens = register_user(api, "user@example.com")
    client, _ = api
    headers = auth_headers(tokens)
    schedule_id = _create(api, headers).json()["items"][0]["id"]

    done = client.patch(
        f"/schedules/{schedule_id}", headers=headers, json={"done": True}
    )
    assert done.status_code == 200
    assert done.json()["done"] is True
    assert done.json()["status"] == "done"
    assert done.json()["completed_at"] is not None

    undone = client.patch(
        f"/schedules/{schedule_id}", headers=headers, json={"done": False}
    )
    assert undone.status_code == 200
    assert undone.json()["done"] is False
    assert undone.json()["completed_at"] is None


def test_update_title_and_time(api: tuple[TestClient, Any]) -> None:
    """修改标题与开始时间时保持原时长。"""
    tokens = register_user(api, "user@example.com")
    client, _ = api
    headers = auth_headers(tokens)
    created = _create(api, headers).json()["items"][0]
    duration = created["end"] - created["start"]
    new_start = created["start"] + 3600

    response = client.patch(
        f"/schedules/{created['id']}",
        headers=headers,
        json={"title": "项目评审（改期）", "start": new_start},
    )

    assert response.status_code == 200
    body = response.json()
    assert body["title"] == "项目评审（改期）"
    assert body["start"] == new_start
    assert body["end"] == new_start + duration


def test_create_rejects_inverted_window(api: tuple[TestClient, Any]) -> None:
    """结束时间早于开始时间应被拒绝。"""
    tokens = register_user(api, "user@example.com")
    client, _ = api
    headers = auth_headers(tokens)

    response = client.post(
        "/schedules",
        headers=headers,
        json={
            "items": [
                {"title": "错误日程", "start": _epoch(18, 10), "end": _epoch(18, 9)}
            ]
        },
    )

    assert response.status_code == 422


def test_delete_schedule(api: tuple[TestClient, Any]) -> None:
    """删除后列表不再包含该日程。"""
    tokens = register_user(api, "user@example.com")
    client, _ = api
    headers = auth_headers(tokens)
    schedule_id = _create(api, headers).json()["items"][0]["id"]

    response = client.delete(f"/schedules/{schedule_id}", headers=headers)

    assert response.status_code == 200
    items = client.get("/schedules", headers=headers).json()["items"]
    assert schedule_id not in [item["id"] for item in items]


def test_create_all_day_schedule(api: tuple[TestClient, Any]) -> None:
    """全天日程不传结束时间时默认占用 24 小时。"""
    tokens = register_user(api, "allday@example.com")
    client, _ = api
    headers = auth_headers(tokens)

    response = client.post(
        "/schedules",
        headers=headers,
        json={
            "items": [
                {
                    "title": "全天活动",
                    "start": _epoch(20, 0),
                    "all_day": True,
                    "urgency": "week",
                }
            ]
        },
    )

    assert response.status_code == 201
    item = response.json()["items"][0]
    assert item["all_day"] is True
    assert item["end"] - item["start"] == 24 * 60 * 60


def test_parse_schedule_requires_login(api: tuple[TestClient, Any]) -> None:
    """未登录不能调用日程解析。"""
    client, _ = api
    assert (
        client.post("/schedules/parse", json={"text": "明天下午三点开会"}).status_code
        == 401
    )


def test_parse_schedule_returns_events(
    api: tuple[TestClient, Any], monkeypatch
) -> None:
    """解析接口按 skill 返回事件结构，并过滤过期事件。"""
    tokens = register_user(api, "parse@example.com")
    client, _ = api
    headers = auth_headers(tokens)

    async def fake_chat(settings, messages):
        return json.dumps(
            {
                "events": [
                    {
                        "title": "毕业典礼",
                        "start": "2027-03-10T09:00:00",
                        "end": "2027-03-10T11:00:00",
                        "all_day": False,
                        "location": "大礼堂",
                        "description": None,
                        "timezone": "Asia/Shanghai",
                    },
                    {
                        "title": "全天开放日",
                        "start": "2027-04-01",
                        "end": None,
                        "all_day": True,
                        "location": "校园",
                        "description": None,
                        "timezone": "Asia/Shanghai",
                    },
                    {
                        "title": "过期会议",
                        "start": "2020-01-01T09:00:00",
                        "end": "2020-01-01T10:00:00",
                        "all_day": False,
                        "location": None,
                        "description": None,
                        "timezone": "Asia/Shanghai",
                    },
                ],
                "reason": None,
            },
            ensure_ascii=False,
        )

    monkeypatch.setattr(schedule_parser, "_default_chat", fake_chat)

    response = client.post(
        "/schedules/parse",
        headers=headers,
        json={"text": "2027 年 3 月 10 日上午 9 点毕业典礼"},
    )

    assert response.status_code == 200
    body = response.json()
    assert [event["title"] for event in body["events"]] == [
        "毕业典礼",
        "全天开放日",
    ]
    assert body["events"][0]["start"] == "2027-03-10T09:00:00+08:00"
    assert body["events"][1]["all_day"] is True
    assert body["events"][1]["start"] == "2027-04-01"
    assert "过期会议" in body["reason"]


def test_schedules_are_isolated_between_users(api: tuple[TestClient, Any]) -> None:
    """不能读取或修改其他用户的日程。"""
    owner = register_user(api, "owner@example.com")
    other = register_user(api, "other@example.com")
    client, _ = api
    schedule_id = _create(api, auth_headers(owner)).json()["items"][0]["id"]

    assert client.get("/schedules", headers=auth_headers(other)).json()["items"] == []
    updated = client.patch(
        f"/schedules/{schedule_id}",
        headers=auth_headers(other),
        json={"done": True},
    )
    assert updated.status_code == 404
    assert (
        client.delete(
            f"/schedules/{schedule_id}", headers=auth_headers(other)
        ).status_code
        == 404
    )
