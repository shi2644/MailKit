"""服务号适配器内部聊天与绑定码测试。"""

from __future__ import annotations

import asyncio

from pydantic import SecretStr
from shared.db.models import ChatMessage, ChatSession, User
from sqlalchemy import select

from app.core.config import settings
from app.schemas.chat import ChatCommandResponse
from app.services import chat_orchestrator, wechat_auth_service

INTERNAL_TOKEN = "internal-token"
INTERNAL_HEADERS = {"X-Internal-Token": INTERNAL_TOKEN}


def _login_mini(client, monkeypatch) -> tuple[str, str]:
    """返回 (access_token, user_id)，模拟没有 UnionID 的小程序登录。"""

    async def fake_session(_code: str) -> dict[str, str]:
        return {"openid": "mini-openid-1"}

    monkeypatch.setattr(wechat_auth_service, "fetch_mini_session", fake_session)
    response = client.post("/auth/wechat/login", json={"code": "mini-code"})
    assert response.status_code == 200
    body = response.json()
    return body["access_token"], body["user"]["id"]


def test_internal_chat_unbound_uses_guest(api, monkeypatch) -> None:
    """服务号未绑定时创建访客账号，可以直接聊天。"""
    client, _sender = api
    monkeypatch.setattr(settings, "internal_api_token", SecretStr(INTERNAL_TOKEN))

    async def fake_orchestrate(*args, **kwargs) -> ChatCommandResponse:
        return ChatCommandResponse(
            intent="chat",
            task="chat",
            message="你好呀",
            session_id="guest-session",
        )

    monkeypatch.setattr(chat_orchestrator, "orchestrate", fake_orchestrate)
    response = client.post(
        "/internal/chat/command",
        json={"mp_openid": "mp-openid-guest", "text": "你好"},
        headers=INTERNAL_HEADERS,
    )
    assert response.status_code == 200
    body = response.json()
    assert body["needs_binding"] is False
    assert body["created"] is True
    assert body["user_id"]
    assert body["message"] == "你好呀"


def test_bind_code_then_internal_chat_uses_same_user(api, monkeypatch) -> None:
    """绑定码把服务号 openid 绑到小程序用户，之后内部聊天命中同一 user_id。"""
    client, _sender = api
    monkeypatch.setattr(settings, "internal_api_token", SecretStr(INTERNAL_TOKEN))
    access_token, user_id = _login_mini(client, monkeypatch)

    code_response = client.post(
        "/internal/wechat/bind-code",
        json={"mp_openid": "mp-openid-1"},
        headers=INTERNAL_HEADERS,
    )
    assert code_response.status_code == 200
    code = code_response.json()["code"]

    bind_response = client.post(
        "/wechat/bind",
        json={"code": code},
        headers={"Authorization": f"Bearer {access_token}"},
    )
    assert bind_response.status_code == 200
    assert bind_response.json()["bound"] is True

    async def fake_orchestrate(*args, **kwargs) -> ChatCommandResponse:
        return ChatCommandResponse(
            intent="chat",
            task="chat",
            message="收到，已处理",
            session_id="session-1",
        )

    monkeypatch.setattr(chat_orchestrator, "orchestrate", fake_orchestrate)
    response = client.post(
        "/internal/chat/command",
        json={"mp_openid": "mp-openid-1", "text": "你好"},
        headers=INTERNAL_HEADERS,
    )
    assert response.status_code == 200
    body = response.json()
    assert body["message"] == "收到，已处理"
    assert body["user_id"] == user_id
    assert body["needs_binding"] is False

    reused = client.post(
        "/wechat/bind",
        json={"code": code},
        headers={"Authorization": f"Bearer {access_token}"},
    )
    assert reused.status_code == 401


def test_internal_chat_requires_token(api, monkeypatch) -> None:
    """缺少服务间令牌时拒绝访问。"""
    client, _sender = api
    monkeypatch.setattr(settings, "internal_api_token", SecretStr(INTERNAL_TOKEN))

    response = client.post(
        "/internal/chat/command",
        json={"mp_openid": "mp-openid-1", "text": "你好"},
    )
    assert response.status_code == 401


def test_internal_chat_disabled_when_token_missing(api, monkeypatch) -> None:
    """主项目没配置服务间令牌时关闭接口。"""
    client, _sender = api
    monkeypatch.setattr(settings, "internal_api_token", SecretStr(""))

    response = client.post(
        "/internal/chat/command",
        json={"mp_openid": "mp-openid-1", "text": "你好"},
        headers={"X-Internal-Token": "anything"},
    )
    assert response.status_code == 503


def test_internal_unbind_requires_rebind(api_factory, monkeypatch) -> None:
    """服务号解绑后即使有 UnionID 也不能继续使用，必须重新绑定。"""
    client, _sender, factory = api_factory
    monkeypatch.setattr(settings, "internal_api_token", SecretStr(INTERNAL_TOKEN))
    access_token, user_id = _login_mini(client, monkeypatch)

    async def set_unionid() -> None:
        async with factory() as session:
            user = await session.get(User, user_id)
            assert user is not None
            user.wechat_unionid = "union-unbind-1"
            await session.commit()

    asyncio.run(set_unionid())

    code = client.post(
        "/internal/wechat/bind-code",
        json={"mp_openid": "mp-openid-unbind"},
        headers=INTERNAL_HEADERS,
    ).json()["code"]
    bound = client.post(
        "/wechat/bind",
        json={"code": code},
        headers={"Authorization": f"Bearer {access_token}"},
    )
    assert bound.status_code == 200

    async def fake_orchestrate(*args, **kwargs) -> ChatCommandResponse:
        return ChatCommandResponse(
            intent="chat",
            task="chat",
            message="收到",
            session_id="session-1",
        )

    monkeypatch.setattr(chat_orchestrator, "orchestrate", fake_orchestrate)
    before = client.post(
        "/internal/chat/command",
        json={
            "mp_openid": "mp-openid-unbind",
            "unionid": "union-unbind-1",
            "text": "你好",
        },
        headers=INTERNAL_HEADERS,
    )
    assert before.status_code == 200
    assert before.json()["user_id"] == user_id

    pending_code = client.post(
        "/internal/wechat/bind-code",
        json={"mp_openid": "mp-openid-unbind"},
        headers=INTERNAL_HEADERS,
    ).json()["code"]

    unbound = client.post(
        "/internal/wechat/unbind",
        json={"mp_openid": "mp-openid-unbind"},
        headers=INTERNAL_HEADERS,
    )
    assert unbound.status_code == 200
    assert unbound.json()["unbound"] is True

    stale_bind = client.post(
        "/wechat/bind",
        json={"code": pending_code},
        headers={"Authorization": f"Bearer {access_token}"},
    )
    assert stale_bind.status_code == 401

    after = client.post(
        "/internal/chat/command",
        json={
            "mp_openid": "mp-openid-unbind",
            "unionid": "union-unbind-1",
            "text": "你好",
        },
        headers=INTERNAL_HEADERS,
    )
    assert after.status_code == 200
    body = after.json()
    assert body["needs_binding"] is False
    assert body["user_id"]
    assert body["message"] == "收到"

    async def binding_cleared() -> bool:
        async with factory() as session:
            user = await session.get(User, user_id)
            assert user is not None
            return user.wechat_mp_openid is None

    assert asyncio.run(binding_cleared()) is True


def test_internal_unbind_unknown_openid_is_noop(api, monkeypatch) -> None:
    """未绑定的服务号解绑时返回 unbound=False。"""
    client, _sender = api
    monkeypatch.setattr(settings, "internal_api_token", SecretStr(INTERNAL_TOKEN))

    response = client.post(
        "/internal/wechat/unbind",
        json={"mp_openid": "mp-openid-never-bound"},
        headers=INTERNAL_HEADERS,
    )
    assert response.status_code == 200
    assert response.json()["unbound"] is False

def test_bind_rejects_account_with_chat_history(api_factory, monkeypatch) -> None:
    """已有聊天或画像的账号不允许绑定服务号。"""
    client, _sender, factory = api_factory
    monkeypatch.setattr(settings, "internal_api_token", SecretStr(INTERNAL_TOKEN))
    access_token, user_id = _login_mini(client, monkeypatch)

    async def seed_chat() -> None:
        from datetime import UTC, datetime

        async with factory() as session:
            session.add(
                ChatSession(
                    user_id=user_id,
                    started_at=datetime.now(UTC),
                    last_active_at=datetime.now(UTC),
                )
            )
            await session.commit()

    asyncio.run(seed_chat())
    code = client.post(
        "/internal/wechat/bind-code",
        json={"mp_openid": "mp-openid-has-chat"},
        headers=INTERNAL_HEADERS,
    ).json()["code"]
    response = client.post(
        "/wechat/bind",
        json={"code": code},
        headers={"Authorization": f"Bearer {access_token}"},
    )
    assert response.status_code == 409
    assert "聊天记录或用户画像" in response.json()["detail"]


def test_bind_moves_guest_chat_to_clean_account(api_factory, monkeypatch) -> None:
    """干净的 App 账号绑定后，访客聊天和画像会迁入该账号。"""
    client, _sender, factory = api_factory
    monkeypatch.setattr(settings, "internal_api_token", SecretStr(INTERNAL_TOKEN))

    async def fake_orchestrate(*args, **kwargs) -> ChatCommandResponse:
        return ChatCommandResponse(
            intent="chat",
            task="chat",
            message="访客回复",
            session_id="guest-session",
        )

    monkeypatch.setattr(chat_orchestrator, "orchestrate", fake_orchestrate)
    guest_response = client.post(
        "/internal/chat/command",
        json={"mp_openid": "mp-openid-merge", "text": "你好"},
        headers=INTERNAL_HEADERS,
    ).json()
    guest_id = guest_response["user_id"]
    access_token, user_id = _login_mini(client, monkeypatch)

    async def seed_guest_chat() -> None:
        from datetime import UTC, datetime

        async with factory() as session:
            chat = ChatSession(
                user_id=guest_id,
                started_at=datetime.now(UTC),
                last_active_at=datetime.now(UTC),
            )
            session.add(chat)
            await session.flush()
            session.add(
                ChatMessage(
                    session_id=chat.id,
                    role="user",
                    content="访客聊天记录",
                )
            )
            await session.commit()

    asyncio.run(seed_guest_chat())
    code = client.post(
        "/internal/wechat/bind-code",
        json={"mp_openid": "mp-openid-merge"},
        headers=INTERNAL_HEADERS,
    ).json()["code"]
    bound = client.post(
        "/wechat/bind",
        json={"code": code},
        headers={"Authorization": f"Bearer {access_token}"},
    )
    assert bound.status_code == 200

    async def verify() -> tuple[bool, bool]:
        async with factory() as session:
            guest = await session.get(User, guest_id)
            target_chat = await session.scalar(
                select(ChatSession).where(ChatSession.user_id == user_id)
            )
            message = await session.scalar(
                select(ChatMessage).where(ChatMessage.content == "访客聊天记录")
            )
            return guest is None, target_chat is not None and message is not None

    assert asyncio.run(verify()) == (True, True)
