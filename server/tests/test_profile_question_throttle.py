"""画像追问节流与身份归一化回归测试。"""

from __future__ import annotations

from types import SimpleNamespace

from app.services.chat_orchestrator import _recent_profile_question
from tests.helpers import auth_headers, register_user


def _assistant(content: str) -> SimpleNamespace:
    return SimpleNamespace(role="assistant", content=content)


def _user(content: str) -> SimpleNamespace:
    return SimpleNamespace(role="user", content=content)


def test_recent_profile_question_detects_identity_question() -> None:
    context = SimpleNamespace(
        recent_messages=[
            _user("你好"),
            _assistant("你现在主要是学生、在职，还是做自己的事？"),
        ]
    )
    assert _recent_profile_question(context) is True


def test_recent_profile_question_has_cooldown() -> None:
    context = SimpleNamespace(
        recent_messages=[
            _assistant("你现在主要是学生、在职，还是做自己的事？"),
            _assistant("听起来不错。"),
            _assistant("今天先这样。"),
            _assistant("好的。"),
            _assistant("我在。"),
            _assistant("还有什么想聊的？"),
        ]
    )
    assert _recent_profile_question(context) is False


def test_identity_fact_marks_other_as_answered(api_factory) -> None:
    client, sender, _ = api_factory
    tokens = register_user((client, sender), "identity-other@example.com")
    headers = auth_headers(tokens)

    response = client.post(
        "/profile/facts",
        json={
            "facts": [
                {
                    "category": "identity",
                    "key": "role",
                    "value": "做自己的事",
                }
            ]
        },
        headers=headers,
    )
    assert response.status_code == 200

    profile = client.get("/profile", headers=headers).json()
    assert profile["identity_type"] == "other"
    assert profile["next_slot"] != "identity_type"


def test_identity_fact_supports_freelancer(api_factory) -> None:
    client, sender, _ = api_factory
    tokens = register_user((client, sender), "identity-free@example.com")
    headers = auth_headers(tokens)

    response = client.post(
        "/profile/facts",
        json={
            "facts": [
                {
                    "category": "identity",
                    "key": "role",
                    "value": "自由职业",
                }
            ]
        },
        headers=headers,
    )
    assert response.status_code == 200

    profile = client.get("/profile", headers=headers).json()
    assert profile["identity_type"] == "freelancer"
    assert profile["next_slot"] != "identity_type"


def test_profile_update_does_not_repeat_recent_identity_question(
    api_factory, monkeypatch
) -> None:
    import asyncio
    import json
    from datetime import UTC, datetime

    from shared.db.models import ChatMessage, ChatSession

    from app.services import schedule_parser

    client, sender, factory = api_factory
    tokens = register_user((client, sender), "identity-repeat@example.com")
    headers = auth_headers(tokens)

    async def seed_session() -> None:
        async with factory() as session:
            from shared.db.models import User

            user = await session.scalar(
                __import__("sqlalchemy").select(User).where(
                    User.login_email == "identity-repeat@example.com"
                )
            )
            assert user is not None
            now = datetime.now(UTC)
            chat = ChatSession(user_id=user.id, last_active_at=now)
            session.add(chat)
            await session.flush()
            session.add(
                ChatMessage(
                    session_id=chat.id,
                    role="assistant",
                    content="你现在主要是学生、在职，还是做自己的事？",
                    created_at=now,
                )
            )
            await session.commit()

    asyncio.run(seed_session())

    async def fake(_settings, messages, **_kwargs):
        system = messages[0]["content"]
        if "用户画像抽取器" in system:
            return json.dumps(
                {
                    "updates": {"personality": ["理性"]},
                    "reply": "记下了",
                    "skip": False,
                },
                ensure_ascii=False,
            )
        return json.dumps(
            {"task": "profile", "action": "update", "confidence": 1.0},
            ensure_ascii=False,
        )

    monkeypatch.setattr(schedule_parser, "_default_chat", fake)

    body = client.post(
        "/chat/command",
        json={"text": "我性格比较理性"},
        headers=headers,
    ).json()
    assert body["task"] == "profile"
    assert "学生、在职" not in body["message"]


def test_chat_strips_recent_identity_question(api_factory, monkeypatch) -> None:
    import asyncio
    from datetime import UTC, datetime

    from shared.db.models import ChatMessage, ChatSession, User
    from sqlalchemy import select

    from app.services import schedule_parser

    client, sender, factory = api_factory
    tokens = register_user((client, sender), "identity-chat@example.com")
    headers = auth_headers(tokens)

    async def seed_session() -> None:
        async with factory() as session:
            user = await session.scalar(
                select(User).where(User.login_email == "identity-chat@example.com")
            )
            assert user is not None
            now = datetime.now(UTC)
            chat = ChatSession(user_id=user.id, last_active_at=now)
            session.add(chat)
            await session.flush()
            session.add(
                ChatMessage(
                    session_id=chat.id,
                    role="assistant",
                    content="你现在主要是学生、在职，还是做自己的事？",
                    created_at=now,
                )
            )
            await session.commit()

    asyncio.run(seed_session())

    async def fake(_settings, _messages, **_kwargs):
        return (
            "听起来不错。\n"
            "你现在主要是学生、在职，还是做自己的事？"
        )

    monkeypatch.setattr(schedule_parser, "_default_chat", fake)

    body = client.post(
        "/chat/command",
        json={"text": "今天心情不错"},
        headers=headers,
    ).json()
    assert body["task"] == "chat"
    assert body["message"] == "听起来不错。"
