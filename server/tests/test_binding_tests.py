"""邮箱绑定测试接口测试。"""

from __future__ import annotations

import asyncio
from datetime import UTC, datetime, timedelta

from shared.db.models import MailboxTestBinding, User
from sqlalchemy import select

from tests.helpers import auth_headers, register_user


def _request_code(client, sender, headers, address: str) -> str:
    """请求绑定验证码并返回。"""
    response = client.post(
        "/mailboxes/verification-codes",
        json={"address": address},
        headers=headers,
    )
    assert response.status_code == 202
    return sender.latest(address, "bind_mailbox")


def _start(client, headers, address: str, code: str | None = None, provider: str = "qq"):
    """发起绑定测试。"""
    payload: dict[str, object] = {"address": address, "provider": provider}
    if code is not None:
        payload["code"] = code
    return client.post(
        "/mailboxes/test-bindings",
        json=payload,
        headers=headers,
    )


def _bind(client, sender, headers, address: str) -> None:
    """走验证码绑定流程。"""
    code = _request_code(client, sender, headers, address)
    response = client.post(
        "/mailboxes",
        json={"address": address, "provider": "qq", "code": code},
        headers=headers,
    )
    assert response.status_code == 201


def test_start_binding_test_sends_token(api) -> None:
    """未绑定地址需要验证码，发送测试邮件后返回待轮询记录。"""
    client, sender = api
    tokens = register_user(api, "user@example.com")
    headers = auth_headers(tokens)
    address = "bind-test@example.com"
    code = _request_code(client, sender, headers, address)

    response = _start(client, headers, address, code)

    assert response.status_code == 201
    body = response.json()
    assert body["status"] == "pending"
    assert body["address"] == address
    token = sender.latest_test(address)
    assert token.startswith("MAILCUE-TEST-")

    poll = client.get(f"/mailboxes/test-bindings/{body['id']}", headers=headers)
    assert poll.status_code == 200
    assert poll.json()["status"] == "pending"


def test_start_binding_test_requires_code_for_new_address(api) -> None:
    """未绑定地址不提供验证码时拒绝发起测试。"""
    client, sender = api
    tokens = register_user(api, "user@example.com")
    headers = auth_headers(tokens)

    response = _start(client, headers, "no-code@example.com")

    assert response.status_code == 400


def test_active_mailbox_can_retest_without_code(api) -> None:
    """已绑定邮箱重测转发不需要再次输入验证码。"""
    client, sender = api
    tokens = register_user(api, "user@example.com")
    headers = auth_headers(tokens)
    _bind(client, sender, headers, "active@example.com")

    response = _start(client, headers, "active@example.com")

    assert response.status_code == 201
    assert response.json()["status"] == "pending"


def test_pending_test_blocks_other_user(api_factory) -> None:
    """同一地址正在验证时，其他用户不能同时发起。"""
    client, sender, factory = api_factory
    register_user((client, sender), "first@example.com")
    second = register_user((client, sender), "second@example.com")
    address = "busy@example.com"

    async def seed_pending() -> None:
        async with factory() as session:
            owner = await session.scalar(
                select(User).where(User.login_email == "first@example.com")
            )
            assert owner is not None
            session.add(
                MailboxTestBinding(
                    user_id=owner.id,
                    address=address,
                    provider="qq",
                    token=f"MAILCUE-TEST-{'b' * 32}",
                    status="pending",
                    expires_at=datetime.now(UTC) + timedelta(minutes=10),
                )
            )
            await session.commit()

    asyncio.run(seed_pending())

    second_headers = auth_headers(second)
    code = _request_code(client, sender, second_headers, address)

    response = _start(client, second_headers, address, code)

    assert response.status_code == 409


def test_poll_reports_success_and_forwarder(api_factory) -> None:
    """worker 标记成功后，轮询返回成功与外层转发地址。"""
    client, sender, factory = api_factory
    tokens = register_user((client, sender), "user@example.com")
    headers = auth_headers(tokens)
    address = "success@example.com"
    code = _request_code(client, sender, headers, address)
    test_id = _start(client, headers, address, code).json()["id"]

    async def mark_success() -> None:
        async with factory() as session:
            binding = await session.scalar(
                select(MailboxTestBinding).where(
                    MailboxTestBinding.id == test_id
                )
            )
            assert binding is not None
            binding.status = "succeeded"
            binding.forwarder_address = "name-form@example.com"
            binding.succeeded_at = datetime.now(UTC)
            await session.commit()

    asyncio.run(mark_success())

    poll = client.get(f"/mailboxes/test-bindings/{test_id}", headers=headers)

    assert poll.status_code == 200
    body = poll.json()
    assert body["status"] == "succeeded"
    assert body["forwarder_address"] == "name-form@example.com"


def test_expired_test_is_marked(api_factory) -> None:
    """超过有效期的测试在轮询时标记为过期。"""
    client, sender, factory = api_factory
    tokens = register_user((client, sender), "user@example.com")
    headers = auth_headers(tokens)
    address = "expired@example.com"
    code = _request_code(client, sender, headers, address)
    test_id = _start(client, headers, address, code).json()["id"]

    async def expire() -> None:
        async with factory() as session:
            binding = await session.scalar(
                select(MailboxTestBinding).where(
                    MailboxTestBinding.id == test_id
                )
            )
            assert binding is not None
            binding.expires_at = datetime.now(UTC) - timedelta(minutes=1)
            await session.commit()

    asyncio.run(expire())

    poll = client.get(f"/mailboxes/test-bindings/{test_id}", headers=headers)

    assert poll.status_code == 200
    assert poll.json()["status"] == "expired"
