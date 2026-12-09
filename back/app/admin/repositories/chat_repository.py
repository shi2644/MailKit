"""管理后台：用户聊天记录与内嵌 Agent 轨迹的只读查询。"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from typing import Any

from shared.db.models import ChatMessage, ChatSession, ChatTrace, User
from sqlalchemy import func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

SESSION_LIMIT = 100
MESSAGE_LIMIT = 500


@dataclass(frozen=True)
class ChatSessionRow:
    """聊天会话列表行。"""

    id: str
    user_id: str
    user_label: str
    login_email: str | None
    message_count: int
    started_at: datetime
    last_active_at: datetime
    summary: str | None
    state_kind: str | None


@dataclass(frozen=True)
class MessageTrace:
    """一条助手回复对应的 Agent 轨迹。"""

    trace_id: str
    route_source: str
    task: str
    action: str
    reason: str | None
    keyword: str | None
    confidence: float
    route_ms: int | None
    handler_ms: int | None
    steps: list[dict[str, Any]]
    llm_calls: list[dict[str, Any]]


@dataclass(frozen=True)
class ChatMessageRow:
    """会话内的一条消息。"""

    id: str
    role: str
    content: str
    task: str | None
    action: str | None
    targets: list[dict[str, Any]]
    trace: MessageTrace | None
    created_at: datetime


@dataclass(frozen=True)
class ChatSessionDetail:
    """会话详情。"""

    session: ChatSessionRow
    messages: list[ChatMessageRow]
    first_message_at: datetime | None
    last_message_at: datetime | None


def _user_label(user: User) -> str:
    """用户展示名：昵称优先，其次登录邮箱。"""
    return user.display_name or user.login_email or user.id


def _dict_list(value: object) -> list[dict[str, Any]]:
    """只保留 JSON 数组中的对象项。"""
    if not isinstance(value, list):
        return []
    return [item for item in value if isinstance(item, dict)]


def _session_row(
    chat_session: ChatSession,
    user: User,
    message_count: int,
) -> ChatSessionRow:
    """组装会话列表行。"""
    state = chat_session.state if isinstance(chat_session.state, dict) else {}
    return ChatSessionRow(
        id=chat_session.id,
        user_id=user.id,
        user_label=_user_label(user),
        login_email=user.login_email,
        message_count=message_count,
        started_at=chat_session.started_at,
        last_active_at=chat_session.last_active_at,
        summary=chat_session.summary,
        state_kind=str(state.get("kind") or "") or None,
    )


def _message_trace(trace: ChatTrace) -> MessageTrace:
    """ORM 轨迹 → 页面结构。"""
    return MessageTrace(
        trace_id=trace.id,
        route_source=trace.route_source,
        task=trace.task,
        action=trace.action,
        reason=trace.reason,
        keyword=trace.keyword,
        confidence=trace.confidence,
        route_ms=trace.route_ms,
        handler_ms=trace.handler_ms,
        steps=_dict_list(trace.steps),
        llm_calls=_dict_list(trace.llm_calls),
    )


class ChatAdminRepository:
    """聊天与轨迹的只读查询。"""

    async def list_sessions(
        self,
        session: AsyncSession,
        *,
        q: str | None = None,
        limit: int = SESSION_LIMIT,
    ) -> list[ChatSessionRow]:
        """按最近活跃倒序列出会话，可按用户邮箱/昵称搜索。"""
        stmt = (
            select(
                ChatSession,
                User,
                func.count(ChatMessage.id).label("message_count"),
            )
            .join(User, User.id == ChatSession.user_id)
            .outerjoin(ChatMessage, ChatMessage.session_id == ChatSession.id)
            .group_by(ChatSession.id, User.id)
            .order_by(ChatSession.last_active_at.desc())
            .limit(limit)
        )
        if q:
            pattern = f"%{q}%"
            stmt = stmt.where(
                or_(
                    User.login_email.ilike(pattern),
                    User.display_name.ilike(pattern),
                )
            )
        rows = (await session.execute(stmt)).all()
        return [
            _session_row(chat_session, user, int(count or 0))
            for chat_session, user, count in rows
        ]

    async def get_session_detail(
        self,
        session: AsyncSession,
        session_id: str,
    ) -> ChatSessionDetail | None:
        """返回会话、用户、消息（最近在上），以及每条助手消息的完整轨迹。"""
        chat_session = await session.get(ChatSession, session_id)
        if chat_session is None:
            return None
        user = await session.get(User, chat_session.user_id)
        if user is None:
            return None
        messages = list(
            await session.scalars(
                select(ChatMessage)
                .where(ChatMessage.session_id == session_id)
                .order_by(ChatMessage.created_at.desc())
                .limit(MESSAGE_LIMIT)
            )
        )
        traces = list(
            await session.scalars(
                select(ChatTrace).where(ChatTrace.session_id == session_id)
            )
        )
        trace_by_message = {
            trace.message_id: _message_trace(trace)
            for trace in traces
            if trace.message_id
        }
        rows = [
            ChatMessageRow(
                id=message.id,
                role=message.role,
                content=message.content,
                task=message.task,
                action=message.action,
                targets=list(message.targets or []),
                trace=trace_by_message.get(message.id),
                created_at=message.created_at,
            )
            for message in messages
        ]
        return ChatSessionDetail(
            session=_session_row(chat_session, user, len(messages)),
            messages=rows,
            first_message_at=rows[-1].created_at if rows else None,
            last_message_at=rows[0].created_at if rows else None,
        )
