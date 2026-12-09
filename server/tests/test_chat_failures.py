"""助手异常留痕测试。"""

from __future__ import annotations

import pytest

from app.schemas.chat import ChatCommandResponse
from app.services import chat_failure_service, chat_orchestrator
from tests.helpers import auth_headers, register_user


def test_orchestrate_exception_is_recorded(api_factory, monkeypatch) -> None:
    """编排抛错时调用异常留痕，并保留原 5xx 行为。"""
    client, sender, _ = api_factory
    tokens = register_user((client, sender), "failure1@example.com")
    headers = auth_headers(tokens)
    recorded: list[dict] = []

    async def fail(*args, **kwargs):
        raise TimeoutError("model timeout")

    async def fake_record(**kwargs) -> bool:
        recorded.append(kwargs)
        return True

    monkeypatch.setattr(chat_orchestrator, "orchestrate", fail)
    monkeypatch.setattr(chat_failure_service, "record_failure", fake_record)

    with pytest.raises(TimeoutError):
        client.post(
            "/chat/command",
            json={"text": "帮我查邮件"},
            headers=headers,
        )

    assert recorded
    assert recorded[0]["source"] == "app"
    assert recorded[0]["stage"] == "orchestrate"
    assert "TimeoutError" in recorded[0]["reason"]
    assert recorded[0]["request_text"] == "帮我查邮件"


def test_empty_reply_is_recorded_and_replaced(api_factory, monkeypatch) -> None:
    """助手返回空内容时落异常，并给客户端可读兜底。"""
    client, sender, _ = api_factory
    tokens = register_user((client, sender), "failure2@example.com")
    headers = auth_headers(tokens)
    recorded: list[dict] = []

    async def empty(*args, **kwargs) -> ChatCommandResponse:
        return ChatCommandResponse(
            intent="chat",
            task="chat",
            message="   ",
            session_id="session-empty",
        )

    async def fake_record(**kwargs) -> bool:
        recorded.append(kwargs)
        return True

    monkeypatch.setattr(chat_orchestrator, "orchestrate", empty)
    monkeypatch.setattr(chat_failure_service, "record_failure", fake_record)

    response = client.post(
        "/chat/command",
        json={"text": "你好"},
        headers=headers,
    )
    assert response.status_code == 200
    assert "没有生成有效回复" in response.json()["message"]
    assert recorded[0]["stage"] == "empty_reply"
