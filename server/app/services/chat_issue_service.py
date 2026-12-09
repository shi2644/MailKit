"""聊天助手问题反馈：`/err` 命令的识别、快照与存档。

反馈只在问题表里留档，不写入聊天消息，也不进入 Agent 路由或模型。
后台可按状态筛选并统一提取分析。
"""

from __future__ import annotations

import logging
import re
from datetime import UTC, datetime

from shared.db.models import AgentIssueReport, ChatMessage, ChatSession, ChatTrace, User
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.repositories import chat_repository
from app.schemas.chat import ChatCommandResponse

logger = logging.getLogger(__name__)

#: `/err` 后可接空格、英文冒号或中文冒号。
_ISSUE_COMMAND = re.compile(r"^/err(?=$|[\s:：])", re.IGNORECASE)
#: 快照里最多保留的最近消息数。
CONTEXT_MESSAGE_LIMIT = 12
#: 单条消息/提示词快照的最大字符数。
SNAPSHOT_TEXT_LIMIT = 2000
#: 轨迹里最多保留的模型调用轮数。
SNAPSHOT_LLM_CALL_LIMIT = 3
#: 问题描述最大字符数。
MAX_ISSUE_CHARS = 2000

ISSUE_ACK = "已记录这条助手问题，本次不会调用助手。"
ISSUE_NEEDS_TEXT = "请在 /err 后写明具体问题，例如：/err 刚才把截止日期说错了。"


def parse_issue_text(text: str) -> str | None:
    """识别 `/err` 命令并返回问题描述；不是该命令时返回 None。"""
    stripped = text.strip()
    match = _ISSUE_COMMAND.match(stripped)
    if match is None:
        return None
    return stripped[match.end() :].lstrip(" \t\r\n:：")[:MAX_ISSUE_CHARS].strip()


def _trim(value: object, limit: int = SNAPSHOT_TEXT_LIMIT) -> str:
    """把任意值收敛成截断后的字符串。"""
    return str(value or "").strip()[:limit]


def _message_snapshot(message: ChatMessage) -> dict[str, object]:
    """一条聊天消息的存档结构；不包含邮件正文。"""
    return {
        "role": message.role,
        "text": _trim(message.content),
        "task": message.task,
        "action": message.action,
        "created_at": message.created_at.isoformat() if message.created_at else None,
    }


def _trace_snapshot(trace: ChatTrace) -> dict[str, object]:
    """上一轮 Agent 轨迹的精简快照，供后台复现问题。"""
    calls: list[dict[str, object]] = []
    for call in (trace.llm_calls or [])[-SNAPSHOT_LLM_CALL_LIMIT:]:
        if not isinstance(call, dict):
            continue
        messages = [
            {
                "role": _trim(item.get("role"), 20),
                "content": _trim(item.get("content")),
            }
            for item in call.get("messages") or []
            if isinstance(item, dict)
        ]
        calls.append(
            {
                "seq": call.get("seq"),
                "purpose": call.get("purpose"),
                "model": call.get("model"),
                "latency_ms": call.get("latency_ms"),
                "error": call.get("error"),
                "messages": messages,
                "response": _trim(call.get("response")),
            }
        )
    return {
        "id": trace.id,
        "task": trace.task,
        "action": trace.action,
        "route_source": trace.route_source,
        "reason": trace.reason,
        "keyword": trace.keyword,
        "confidence": trace.confidence,
        "steps": trace.steps or [],
        "reply": trace.reply,
        "llm_calls": calls,
    }


async def _find_session(
    session: AsyncSession,
    user: User,
    session_id: str | None,
) -> ChatSession | None:
    """按客户端会话 ID 或最近活跃会话定位反馈上下文。"""
    if session_id:
        owned = await chat_repository.get_owned_session(session, session_id, user.id)
        if owned is not None:
            return owned
    return await chat_repository.get_latest_session(session, user.id)


async def _latest_trace(
    session: AsyncSession,
    chat_session: ChatSession,
    messages: list[ChatMessage],
) -> ChatTrace | None:
    """取最后一条助手回复对应的轨迹；找不到时退回会话最近一条。"""
    assistant = next(
        (message for message in reversed(messages) if message.role == "assistant"),
        None,
    )
    if assistant is not None:
        trace = await session.scalar(select(ChatTrace).where(ChatTrace.message_id == assistant.id))
        if trace is not None:
            return trace
    return await session.scalar(
        select(ChatTrace)
        .where(ChatTrace.session_id == chat_session.id)
        .order_by(ChatTrace.created_at.desc())
        .limit(1)
    )


async def _build_context(
    session: AsyncSession,
    chat_session: ChatSession | None,
) -> dict[str, object]:
    """保存反馈发生时的最近对话与上一轮轨迹。"""
    if chat_session is None:
        return {"messages": [], "summary": None, "trace": None}
    messages = await chat_repository.list_messages(
        session,
        chat_session.id,
        limit=CONTEXT_MESSAGE_LIMIT,
    )
    trace = await _latest_trace(session, chat_session, messages)
    return {
        "session_id": chat_session.id,
        "summary": chat_session.summary,
        "messages": [_message_snapshot(message) for message in messages],
        "trace": _trace_snapshot(trace) if trace is not None else None,
        "captured_at": datetime.now(UTC).isoformat(),
    }


async def record_issue(
    session: AsyncSession,
    user: User,
    text: str,
    *,
    source: str = "app",
    session_id: str | None = None,
) -> ChatCommandResponse:
    """记录一条 `/err` 反馈，不进入 Agent；返回给客户端的确认回复。"""
    issue_text = parse_issue_text(text)
    if issue_text is None:
        raise ValueError("not an issue command")
    if not issue_text:
        return ChatCommandResponse(
            intent="issue_report",
            task="issue_report",
            message=ISSUE_NEEDS_TEXT,
            session_id=session_id,
        )

    chat_session = await _find_session(session, user, session_id)
    context = await _build_context(session, chat_session)
    report = AgentIssueReport(
        user_id=user.id,
        session_id=chat_session.id if chat_session is not None else None,
        source=(source or "app")[:20],
        issue_text=issue_text,
        context=context,
        status="open",
    )
    session.add(report)
    try:
        await session.commit()
    except Exception as exc:  # noqa: BLE001 - 记录失败不抛出给聊天客户端
        logger.warning(
            "agent_issue_report_store_failed",
            extra={"error_type": type(exc).__name__},
        )
        await session.rollback()
        return ChatCommandResponse(
            intent="issue_report",
            task="issue_report",
            message="问题记录失败，请稍后重试。",
            session_id=chat_session.id if chat_session is not None else session_id,
        )

    logger.info(
        "agent_issue_report_recorded",
        extra={"report_id": report.id, "source": report.source},
    )
    return ChatCommandResponse(
        intent="issue_report",
        task="issue_report",
        message=ISSUE_ACK,
        session_id=chat_session.id if chat_session is not None else session_id,
    )
