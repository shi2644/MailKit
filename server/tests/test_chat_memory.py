"""聊天记忆：会话、历史、上下文注入与滚动摘要。"""

from __future__ import annotations

import asyncio
import json
from datetime import UTC, datetime, timedelta

from shared.db.models import ChatMessage, ChatSession, ChatTrace, User
from sqlalchemy import select

from app.services import chat_memory_service, llm_trace, schedule_parser
from tests.helpers import auth_headers, register_user


def _fake_chat(
    monkeypatch,
    *,
    chat_reply: str = "我在。",
    summary: str = "用户在准备考试，最近压力较大。",
) -> list[list[dict[str, str]]]:
    """记录模型输入，并按路由/闲聊/摘要返回固定结果。"""
    calls: list[list[dict[str, str]]] = []

    async def fake(
        settings,
        messages: list[dict[str, str]],
        *,
        json_mode: bool = True,
    ) -> str:
        calls.append(messages)
        if json_mode:
            return json.dumps(
                {
                    "task": "chat",
                    "action": "none",
                    "keyword": "",
                    "confidence": 0.9,
                },
                ensure_ascii=False,
            )
        if "对话记忆压缩器" in messages[0]["content"]:
            return summary
        return chat_reply

    monkeypatch.setattr(schedule_parser, "_default_chat", fake)
    return calls


def test_chat_creates_session_and_history(api_factory, monkeypatch) -> None:
    """首次对话创建会话，后续请求复用并可按会话回看。"""
    client, sender, _ = api_factory
    tokens = register_user((client, sender), "memory1@example.com")
    headers = auth_headers(tokens)
    _fake_chat(monkeypatch)

    first = client.post("/chat/command", json={"text": "你好呀"}, headers=headers)
    assert first.status_code == 200
    session_id = first.json()["session_id"]
    assert session_id

    second = client.post(
        "/chat/command",
        json={"text": "今天有点累", "session_id": session_id},
        headers=headers,
    )
    assert second.status_code == 200
    assert second.json()["session_id"] == session_id

    history = client.get(
        "/chat/history",
        params={"session_id": session_id},
        headers=headers,
    )
    assert history.status_code == 200
    body = history.json()
    assert body["session_id"] == session_id
    assert [item["role"] for item in body["messages"]] == [
        "user",
        "assistant",
        "user",
        "assistant",
    ]
    assert body["messages"][0]["text"] == "你好呀"
    assert body["messages"][1]["text"] == "我在。"


def test_chat_history_is_scoped_to_owner(api_factory, monkeypatch) -> None:
    """不能通过会话 ID 读取其他用户的聊天记录。"""
    client, sender, _ = api_factory
    _fake_chat(monkeypatch)
    user_a = register_user((client, sender), "memory2a@example.com")
    response = client.post(
        "/chat/command",
        json={"text": "你好呀"},
        headers=auth_headers(user_a),
    )
    session_id = response.json()["session_id"]

    user_b = register_user((client, sender), "memory2b@example.com")
    denied = client.get(
        "/chat/history",
        params={"session_id": session_id},
        headers=auth_headers(user_b),
    )
    assert denied.status_code == 404

    empty = client.get("/chat/history", headers=auth_headers(user_b))
    assert empty.status_code == 200
    assert empty.json()["messages"] == []


def test_router_receives_recent_turns(api_factory, monkeypatch) -> None:
    """路由提示词带上最近对话，便于处理省略和指代。"""
    client, sender, _ = api_factory
    tokens = register_user((client, sender), "memory3@example.com")
    headers = auth_headers(tokens)
    calls = _fake_chat(monkeypatch)

    first = client.post("/chat/command", json={"text": "你好呀"}, headers=headers)
    session_id = first.json()["session_id"]
    client.post(
        "/chat/command",
        json={"text": "今天有点累", "session_id": session_id},
        headers=headers,
    )

    router_calls = [messages for messages in calls if "MailKit 的调度器" in messages[0]["content"]]
    assert len(router_calls) == 2
    second_router_input = router_calls[1][1]["content"]
    assert "你好呀" in second_router_input
    assert "我在。" in second_router_input


def test_chat_summary_compacts_old_messages(api_factory, monkeypatch) -> None:
    """超过窗口阈值后，较早消息进入摘要并标记为已压缩。"""
    client, sender, factory = api_factory
    tokens = register_user((client, sender), "memory4@example.com")
    headers = auth_headers(tokens)
    _fake_chat(monkeypatch)

    session_id = ""
    for index in range(7):
        payload: dict[str, object] = {"text": f"第{index}句"}
        if session_id:
            payload["session_id"] = session_id
        response = client.post("/chat/command", json=payload, headers=headers)
        assert response.status_code == 200
        session_id = response.json()["session_id"]

    async def inspect():
        async with factory() as session:
            chat_session = await session.get(ChatSession, session_id)
            messages = list(
                await session.scalars(
                    select(ChatMessage)
                    .where(ChatMessage.session_id == session_id)
                    .order_by(ChatMessage.created_at.asc())
                )
            )
            return chat_session, messages

    chat_session, messages = asyncio.run(inspect())
    assert chat_session is not None
    assert chat_session.summary == "用户在准备考试，最近压力较大。"
    assert chat_session.summary_updated_at is not None
    assert len(messages) == 14
    assert sum(1 for item in messages if item.summarized_at is not None) == 6


def test_idle_session_summary_carries_over(api_factory, monkeypatch) -> None:
    """超过 24 小时未活动时，旧会话摘要带入新会话。"""
    client, sender, factory = api_factory
    tokens = register_user((client, sender), "memory6@example.com")
    headers = auth_headers(tokens)
    _fake_chat(monkeypatch)

    async def seed() -> str:
        async with factory() as session:
            user = await session.scalar(
                select(User).where(User.login_email == "memory6@example.com")
            )
            assert user is not None
            old_time = datetime.now(UTC) - timedelta(hours=25)
            old = ChatSession(
                user_id=user.id,
                started_at=old_time,
                last_active_at=old_time,
            )
            session.add(old)
            await session.flush()
            session.add(
                ChatMessage(
                    session_id=old.id,
                    role="user",
                    content="我在准备考研",
                    created_at=old_time,
                )
            )
            await session.commit()
            return old.id

    old_session_id = asyncio.run(seed())
    response = client.post("/chat/command", json={"text": "你好呀"}, headers=headers)
    new_session_id = response.json()["session_id"]
    assert new_session_id != old_session_id

    async def inspect():
        async with factory() as session:
            return await session.get(ChatSession, new_session_id)

    new_session = asyncio.run(inspect())
    assert new_session is not None
    assert new_session.summary == "用户在准备考试，最近压力较大。"
    assert new_session.summary_updated_at is not None


def test_purge_expired_chat_memory(api_factory) -> None:
    """超过保留期的原文与会话会被清理。"""
    client, sender, factory = api_factory
    register_user((client, sender), "memory5@example.com")

    async def seed_and_purge():
        async with factory() as session:
            user = await session.scalar(
                select(User).where(User.login_email == "memory5@example.com")
            )
            assert user is not None
            now = datetime.now(UTC)
            recent = ChatSession(
                user_id=user.id,
                started_at=now,
                last_active_at=now,
            )
            stale = ChatSession(
                user_id=user.id,
                started_at=now - timedelta(days=200),
                last_active_at=now - timedelta(days=200),
            )
            session.add_all([recent, stale])
            await session.flush()
            session.add_all(
                [
                    ChatMessage(
                        session_id=recent.id,
                        role="user",
                        content="过期原文",
                        created_at=now - timedelta(days=100),
                    ),
                    ChatMessage(
                        session_id=recent.id,
                        role="user",
                        content="最近原文",
                        created_at=now,
                    ),
                    ChatMessage(
                        session_id=stale.id,
                        role="user",
                        content="过期会话",
                        created_at=now - timedelta(days=200),
                    ),
                ]
            )
            await session.commit()
            result = await chat_memory_service.purge_expired(session, now=now)
            remaining_sessions = list(await session.scalars(select(ChatSession)))
            return result, remaining_sessions

    (deleted_messages, deleted_sessions), remaining = asyncio.run(seed_and_purge())
    assert deleted_messages == 2
    assert deleted_sessions == 1
    assert len(remaining) == 1


def test_chat_turn_records_agent_trace(api_factory, monkeypatch) -> None:
    """每轮对话记录路由来源、判断依据与执行步骤。"""
    client, sender, factory = api_factory
    tokens = register_user((client, sender), "memory7@example.com")
    headers = auth_headers(tokens)
    _fake_chat(monkeypatch)

    response = client.post(
        "/chat/command", json={"text": "你好呀"}, headers=headers
    )
    assert response.status_code == 200
    session_id = response.json()["session_id"]

    async def check() -> ChatTrace | None:
        async with factory() as session:
            return await session.scalar(
                select(ChatTrace).where(ChatTrace.session_id == session_id)
            )

    trace = asyncio.run(check())
    assert trace is not None
    assert trace.task == "chat"
    assert trace.route_source == "llm"
    assert trace.message_id
    assert trace.handler_ms is not None
    steps = trace.steps or []
    assert [step.get("step") for step in steps] == [
        "context",
        "route",
        "execute",
        "result",
    ]


def test_chat_turn_records_llm_calls(api_factory, monkeypatch) -> None:
    """一轮里的每次模型调用都记录提示词与输出。"""
    client, sender, factory = api_factory
    tokens = register_user((client, sender), "memory8@example.com")
    headers = auth_headers(tokens)

    async def fake(settings, messages, *, json_mode: bool = True):
        llm_trace.record(
            messages=messages,
            response='{"task":"chat"}',
            latency_ms=5,
            model="test-model",
        )
        if json_mode:
            return json.dumps(
                {
                    "task": "chat",
                    "action": "none",
                    "keyword": "",
                    "confidence": 0.9,
                },
                ensure_ascii=False,
            )
        return "我在。"

    monkeypatch.setattr(schedule_parser, "_default_chat", fake)

    response = client.post(
        "/chat/command", json={"text": "你好呀"}, headers=headers
    )
    assert response.status_code == 200
    session_id = response.json()["session_id"]

    async def check() -> ChatTrace | None:
        async with factory() as session:
            return await session.scalar(
                select(ChatTrace).where(ChatTrace.session_id == session_id)
            )

    trace = asyncio.run(check())
    assert trace is not None
    llm_calls = trace.llm_calls or []
    assert len(llm_calls) >= 1
    purposes = {call.get("purpose") for call in llm_calls}
    assert "意图路由" in purposes
    first = llm_calls[0]
    assert first["messages"][0]["role"] == "system"
    assert first["messages"][0]["content"]
    assert first["response"] == '{"task":"chat"}'
