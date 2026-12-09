"""测试辅助函数。"""

from __future__ import annotations

from typing import Any


def register_user(
    api: tuple[Any, Any],
    email: str,
    display_name: str | None = None,
) -> dict[str, Any]:
    """通过验证码注册用户并返回令牌。"""
    client, sender = api
    response = client.post(
        "/auth/verification-codes",
        json={"email": email, "purpose": "register"},
    )
    assert response.status_code == 202

    code = sender.latest(email, "register")
    response = client.post(
        "/auth/register",
        json={"email": email, "code": code, "display_name": display_name},
    )
    assert response.status_code == 201
    return response.json()


def auth_headers(tokens: dict[str, Any]) -> dict[str, str]:
    """构造 Bearer 鉴权头。"""
    return {"Authorization": f"Bearer {tokens['access_token']}"}
