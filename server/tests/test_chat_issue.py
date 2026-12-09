"""聊天助手问题反馈：`/err` 只存档、不进入 Agent。"""

from __future__ import annotations

import asyncio
from datetime import UTC, datetime

from shared.db.models import (
    AgentIssueReport,
    ChatMessage,
    ChatSession,
    ChatTrace,
)
from sqlalchemy import func, select

from app.services.chat_issue_service import parse_issue_text
from tests.helpers import auth_headers, register_user


def test_parse_issue_command() -> None:
    """只识别独立的 /err 命令，不误伤普通文本。"""
    assert parse_issue_text("/err 日期说错了") == "日期说错了"
    assert parse_issue_text("/ERR：日期说错了") == "日期说错了"
    assert parse_issue_text("/err") == ""
    assert parse_issue_text("/error 普通文本") is None
    assert parse_issue_text("请 /err 一下") is None


def test_issue_command_records_without_agent(api_factory) -> None:
    """/err 落库为问题反馈，不产生聊天消息或 Agent 轨迹。"""
    client, sender, factory = api_factory
    tokens = register_user((client, sender), "issue@example.com")
    headers = auth_headers(tokens)

    response = client.post(
        "/chat/command",
        json={"text": "/err 刚才把截止日期说错了"},
        headers=headers,
    )

    assert response.status_code == 200
    body = response.json()
    assert body["task"] == "issue_report"
    assert body["intent"] == "issue_report"
    assert "已记录" in body["message"]
    assert body["affected"] == 0

    async def load() -> tuple[int, int, int]:
        async with factory() as session:
            issues = await session.scalar(select(func.count(AgentIssueReport.id)))
            messages = await session.scalar(select(func.count(ChatMessage.id)))
            traces = await session.scalar(select(func.count(ChatTrace.id)))
            return int(issues or 0), int(messages or 0), int(traces or 0)

    issues, messages, traces = asyncio.run(load())
    assert issues == 1
    assert messages == 0
    assert traces == 0


def test_issue_command_snapshots_recent_context(api_factory) -> None:
    """反馈会保存最近对话与上一轮 Agent 轨迹，原聊天不被改写。"""
    client, sender, factory = api_factory
    tokens = register_user((client, sender), "issue2@example.com")
    headers = auth_headers(tokens)
    user_id = tokens["user"]["id"]

    async def seed() -> str:
        async with factory() as session:
            now = datetime.now(UTC)
            chat_session = ChatSession(
                user_id=user_id,
                started_at=now,
                last_active_at=now,
            )
            session.add(chat_session)
            await session.flush()
            session.add(
                ChatMessage(
                    session_id=chat_session.id,
                    role="user",
                    content="提醒我明天下午三点开会",
                    created_at=now,
                )
            )
            assistant = ChatMessage(
                session_id=chat_session.id,
                role="assistant",
                content="好的，已安排在明天 15:00。",
                task="calendar",
                action="create",
                created_at=now,
            )
            session.add(assistant)
            await session.flush()
            session.add(
                ChatTrace(
                    user_id=user_id,
                    session_id=chat_session.id,
                    message_id=assistant.id,
                    task="calendar",
                    action="create",
                    route_source="rule",
                    reason="规则命中：calendar/create",
                    confidence=0.9,
                    steps=[{"step": "handle", "title": "创建日程"}],
                    reply=assistant.content,
                    created_at=now,
                )
            )
            await session.commit()
            return chat_session.id

    session_id = asyncio.run(seed())

    response = client.post(
        "/chat/command",
        json={
            "text": "/err 刚才日期解析错了，应该是后天",
            "session_id": session_id,
        },
        headers=headers,
    )

    assert response.status_code == 200
    assert response.json()["session_id"] == session_id

    async def load() -> tuple[AgentIssueReport, int]:
        async with factory() as session:
            report = await session.scalar(select(AgentIssueReport))
            message_count = await session.scalar(select(func.count(ChatMessage.id)))
            assert report is not None
            return report, int(message_count or 0)

    report, message_count = asyncio.run(load())
    assert report.session_id == session_id
    assert report.issue_text == "刚才日期解析错了，应该是后天"
    assert message_count == 2
    context = report.context or {}
    messages = context.get("messages") or []
    assert [item["role"] for item in messages] == ["user", "assistant"]
    assert messages[-1]["text"] == "好的，已安排在明天 15:00。"
    trace = context.get("trace") or {}
    assert trace["task"] == "calendar"
    assert trace["reason"] == "规则命中：calendar/create"


def test_empty_issue_command_does_not_record(api_factory) -> None:
    """只有 /err 没有描述时提示补充，不写入记录。"""
    client, sender, factory = api_factory
    tokens = register_user((client, sender), "issue3@example.com")
    headers = auth_headers(tokens)

    response = client.post(
        "/chat/command",
        json={"text": "/err"},
        headers=headers,
    )

    assert response.status_code == 200
    assert "请在 /err 后写明具体问题" in response.json()["message"]

    async def count() -> int:
        async with factory() as session:
            return int(await session.scalar(select(func.count(AgentIssueReport.id))) or 0)

    assert asyncio.run(count()) == 0
