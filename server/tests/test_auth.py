"""注册、登录与令牌接口测试。"""

from __future__ import annotations

from tests.helpers import register_user


def test_register_creates_user_and_tokens(api) -> None:
    """注册成功应返回令牌与用户信息。"""
    _client, _sender = api
    tokens = register_user(api, "user@example.com", "Luo")

    assert tokens["token_type"] == "bearer"
    assert tokens["user"]["login_email"] == "user@example.com"
    assert tokens["user"]["display_name"] == "Luo"
    assert tokens["user"]["onboarding_state"] == "registered"


def test_login_refresh_and_logout(api) -> None:
    """登录后可刷新令牌，旧 refresh token 失效，退出后不可再刷新。"""
    client, sender = api
    register_user(api, "user@example.com")

    response = client.post(
        "/auth/verification-codes",
        json={"email": "user@example.com", "purpose": "login"},
    )
    assert response.status_code == 202
    code = sender.latest("user@example.com", "login")

    response = client.post(
        "/auth/login",
        json={"email": "user@example.com", "code": code},
    )
    assert response.status_code == 200
    tokens = response.json()

    response = client.post(
        "/auth/refresh",
        json={"refresh_token": tokens["refresh_token"]},
    )
    assert response.status_code == 200
    refreshed = response.json()
    assert refreshed["refresh_token"] != tokens["refresh_token"]

    response = client.post(
        "/auth/refresh",
        json={"refresh_token": tokens["refresh_token"]},
    )
    assert response.status_code == 401

    response = client.post(
        "/auth/logout",
        json={"refresh_token": refreshed["refresh_token"]},
    )
    assert response.status_code == 200

    response = client.post(
        "/auth/refresh",
        json={"refresh_token": refreshed["refresh_token"]},
    )
    assert response.status_code == 401


def test_login_requires_registered_email(api) -> None:
    """未注册邮箱请求登录验证码应返回 404。"""
    client, _sender = api
    response = client.post(
        "/auth/verification-codes",
        json={"email": "missing@example.com", "purpose": "login"},
    )
    assert response.status_code == 404


def test_register_rejects_wrong_code(api) -> None:
    """验证码错误应返回 401。"""
    client, sender = api
    response = client.post(
        "/auth/verification-codes",
        json={"email": "user@example.com", "purpose": "register"},
    )
    assert response.status_code == 202

    real_code = sender.latest("user@example.com", "register")
    wrong_code = "000000" if real_code != "000000" else "111111"
    response = client.post(
        "/auth/register",
        json={"email": "user@example.com", "code": wrong_code},
    )
    assert response.status_code == 401


def test_register_rejects_existing_email(api) -> None:
    """已注册邮箱再次请求注册验证码应返回 409。"""
    client, _sender = api
    register_user(api, "user@example.com")

    response = client.post(
        "/auth/verification-codes",
        json={"email": "user@example.com", "purpose": "register"},
    )
    assert response.status_code == 409
