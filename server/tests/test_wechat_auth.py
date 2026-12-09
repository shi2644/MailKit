"""小程序微信一键登录测试。"""

from __future__ import annotations

from app.services import wechat_auth_service


def test_wechat_login_creates_and_reuses_unionid_user(api, monkeypatch) -> None:
    """首次登录创建无邮箱用户，再次登录复用同一个用户。"""
    client, _sender = api

    async def fake_session(code: str) -> dict[str, str]:
        assert code == "mini-code"
        return {"openid": "mini-openid-1", "unionid": "unionid-1"}

    monkeypatch.setattr(wechat_auth_service, "fetch_mini_session", fake_session)

    first = client.post("/auth/wechat/login", json={"code": "mini-code"})
    assert first.status_code == 200
    first_body = first.json()
    assert first_body["user"]["login_email"] is None
    assert first_body["user"]["display_name"] == "微信用户"

    second = client.post("/auth/wechat/login", json={"code": "mini-code"})
    assert second.status_code == 200
    assert second.json()["user"]["id"] == first_body["user"]["id"]


def test_wechat_login_without_unionid_creates_mini_user(api, monkeypatch) -> None:
    """没有 UnionID 时仍可登录，后续用绑定码补服务号身份。"""
    client, _sender = api

    async def fake_session(_code: str) -> dict[str, str]:
        return {"openid": "mini-openid-1"}

    monkeypatch.setattr(wechat_auth_service, "fetch_mini_session", fake_session)

    first = client.post("/auth/wechat/login", json={"code": "mini-code"})
    assert first.status_code == 200
    first_body = first.json()
    assert first_body["user"]["login_email"] is None

    second = client.post("/auth/wechat/login", json={"code": "mini-code"})
    assert second.status_code == 200
    assert second.json()["user"]["id"] == first_body["user"]["id"]


def test_wechat_login_rejects_wechat_error(api, monkeypatch) -> None:
    """微信返回 errcode 时按登录失败处理。"""
    client, _sender = api

    async def fake_session(_code: str) -> dict[str, object]:
        return {"errcode": 40029, "errmsg": "invalid code"}

    monkeypatch.setattr(wechat_auth_service, "fetch_mini_session", fake_session)

    response = client.post("/auth/wechat/login", json={"code": "bad-code"})
    assert response.status_code == 401
