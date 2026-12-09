"""邮箱绑定接口测试。"""

from __future__ import annotations

from tests.helpers import auth_headers, register_user


def test_bind_list_and_unbind_mailbox(api) -> None:
    """绑定、列表与软解绑应形成闭环。"""
    client, sender = api
    tokens = register_user(api, "user@example.com")
    headers = auth_headers(tokens)

    response = client.post(
        "/mailboxes/verification-codes",
        json={"address": "user@example.com"},
        headers=headers,
    )
    assert response.status_code == 202
    code = sender.latest("user@example.com", "bind_mailbox")

    response = client.post(
        "/mailboxes",
        json={
            "address": "user@example.com",
            "provider": "qq",
            "code": code,
        },
        headers=headers,
    )
    assert response.status_code == 201
    mailbox = response.json()
    assert mailbox["address"] == "user@example.com"
    assert mailbox["auth_type"] == "forward"
    assert mailbox["status"] == "active"
    assert mailbox["is_default"] is True

    response = client.get("/mailboxes", headers=headers)
    assert response.status_code == 200
    assert len(response.json()["items"]) == 1

    response = client.delete(f"/mailboxes/{mailbox['id']}", headers=headers)
    assert response.status_code == 200

    response = client.get("/mailboxes", headers=headers)
    assert response.json()["items"] == []


def test_mailbox_requires_login(api) -> None:
    """未登录访问邮箱列表应返回 401。"""
    client, _sender = api
    assert client.get("/mailboxes").status_code == 401


def _bind(client, sender, headers, address: str, provider: str = "qq") -> dict:
    """完成一次验证码绑定并返回邮箱信息。"""
    response = client.post(
        "/mailboxes/verification-codes",
        json={"address": address},
        headers=headers,
    )
    assert response.status_code == 202
    code = sender.latest(address.strip().lower(), "bind_mailbox")
    response = client.post(
        "/mailboxes",
        json={"address": address, "provider": provider, "code": code},
        headers=headers,
    )
    assert response.status_code == 201
    return response.json()


def test_bind_conflict_for_gmail_variants(api) -> None:
    """Gmail 的点号、+tag 与大小写都指向同一邮箱，不能重复绑定。"""
    client, sender = api
    tokens = register_user(api, "user@example.com")
    _bind(client, sender, auth_headers(tokens), "First.Last+tag@gmail.com")

    other = auth_headers(register_user(api, "other@example.com"))
    for address in (
        "firstlast@gmail.com",
        "first.last@gmail.com",
        "FIRST.LAST@GMAIL.COM",
    ):
        response = client.post(
            "/mailboxes/verification-codes",
            json={"address": address},
            headers=other,
        )
        assert response.status_code == 409, address


def test_bind_conflict_for_qq_and_foxmail(api) -> None:
    """同一 QQ 数字账号的 @qq.com 与 @foxmail.com 是同一邮箱。"""
    client, sender = api
    tokens = register_user(api, "user@example.com")
    _bind(client, sender, auth_headers(tokens), "123456@qq.com")

    other = auth_headers(register_user(api, "other@example.com"))
    response = client.post(
        "/mailboxes/verification-codes",
        json={"address": "123456@foxmail.com"},
        headers=other,
    )
    assert response.status_code == 409


def test_bind_conflict_for_used_address(api) -> None:
    """同一地址已被绑定后，其他用户请求绑定验证码应返回 409。"""
    client, sender = api
    tokens = register_user(api, "user@example.com")
    headers = auth_headers(tokens)

    response = client.post(
        "/mailboxes/verification-codes",
        json={"address": "shared@example.com"},
        headers=headers,
    )
    assert response.status_code == 202
    code = sender.latest("shared@example.com", "bind_mailbox")

    response = client.post(
        "/mailboxes",
        json={"address": "shared@example.com", "provider": "qq", "code": code},
        headers=headers,
    )
    assert response.status_code == 201

    other_tokens = register_user(api, "other@example.com")
    response = client.post(
        "/mailboxes/verification-codes",
        json={"address": "shared@example.com"},
        headers=auth_headers(other_tokens),
    )
    assert response.status_code == 409
