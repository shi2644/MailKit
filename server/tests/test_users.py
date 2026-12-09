"""当前用户资料接口测试。"""

from __future__ import annotations

from typing import Any

from fastapi.testclient import TestClient

from tests.helpers import auth_headers, register_user


def test_get_me_returns_registered_user(
    api: tuple[TestClient, Any],
) -> None:
    """登录后可读取真实姓名与登录邮箱。"""
    tokens = register_user(api, "user@example.com", "罗雨欣")
    client, _ = api

    response = client.get("/users/me", headers=auth_headers(tokens))

    assert response.status_code == 200
    body = response.json()
    assert body["id"] == tokens["user"]["id"]
    assert body["login_email"] == "user@example.com"
    assert body["display_name"] == "罗雨欣"
    assert body["locale"] == "zh-CN"
    assert body["timezone"] == "Asia/Shanghai"
    assert body["onboarding_state"] == "registered"
    assert body["created_at"]


def test_patch_me_updates_display_name(
    api: tuple[TestClient, Any],
) -> None:
    """改名后再次读取应返回新姓名，并去掉首尾空白。"""
    tokens = register_user(api, "user@example.com", None)
    client, _ = api

    response = client.patch(
        "/users/me",
        headers=auth_headers(tokens),
        json={"display_name": "  新名字  "},
    )

    assert response.status_code == 200
    assert response.json()["display_name"] == "新名字"

    again = client.get("/users/me", headers=auth_headers(tokens))
    assert again.status_code == 200
    assert again.json()["display_name"] == "新名字"


def test_patch_me_rejects_blank_display_name(
    api: tuple[TestClient, Any],
) -> None:
    """空白姓名不应写入数据库。"""
    tokens = register_user(api, "user@example.com", "原名")
    client, _ = api

    response = client.patch(
        "/users/me",
        headers=auth_headers(tokens),
        json={"display_name": "   "},
    )

    assert response.status_code == 422

    again = client.get("/users/me", headers=auth_headers(tokens))
    assert again.json()["display_name"] == "原名"


def test_users_me_requires_login(api: tuple[TestClient, Any]) -> None:
    """未携带令牌时返回 401。"""
    client, _ = api

    response = client.get("/users/me")

    assert response.status_code == 401
