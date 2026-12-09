"""聊天会话与消息的数据库读写。"""

from __future__ import annotations

from datetime import datetime

from shared.db.models import ChatMessage, ChatSession
from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession


async def get_owned_session(
    session: AsyncSession,
    session_id: str,
    user_id: str,
) -> ChatSession | None:
    """按 ID 查询属于指定用户的会话。"""
    return await session.scalar(
        select(ChatSession).where(
            ChatSession.id == session_id,
            ChatSession.user_id == user_id,
        )
    )


async def get_latest_session(
    session: AsyncSession,
    user_id: str,
) -> ChatSession | None:
    """返回用户最近活跃的会话。"""
    return await session.scalar(
        select(ChatSession)
        .where(ChatSession.user_id == user_id)
        .order_by(ChatSession.last_active_at.desc())
        .limit(1)
    )


async def create_session(
    session: AsyncSession,
    user_id: str,
    now: datetime,
) -> ChatSession:
    """创建一条新会话并分配 ID。"""
    chat_session = ChatSession(
        user_id=user_id,
        started_at=now,
        last_active_at=now,
    )
    session.add(chat_session)
    await session.flush()
    return chat_session


async def list_messages(
    session: AsyncSession,
    chat_session_id: str,
    *,
    limit: int,
) -> list[ChatMessage]:
    """按时间升序返回最近 `limit` 条消息。"""
    rows = list(
        await session.scalars(
            select(ChatMessage)
            .where(ChatMessage.session_id == chat_session_id)
            .order_by(ChatMessage.created_at.desc())
            .limit(limit)
        )
    )
    rows.reverse()
    return rows


async def list_unsummarized_messages(
    session: AsyncSession,
    chat_session_id: str,
) -> list[ChatMessage]:
    """返回尚未压缩进摘要的消息，按时间升序。"""
    return list(
        await session.scalars(
            select(ChatMessage)
            .where(
                ChatMessage.session_id == chat_session_id,
                ChatMessage.summarized_at.is_(None),
            )
            .order_by(ChatMessage.created_at.asc())
        )
    )


async def get_latest_assistant_targets(
    session: AsyncSession,
    chat_session_id: str,
) -> ChatMessage | None:
    """返回最近一条带对象引用的助手消息。"""
    return await session.scalar(
        select(ChatMessage)
        .where(
            ChatMessage.session_id == chat_session_id,
            ChatMessage.role == "assistant",
            ChatMessage.targets.is_not(None),
        )
        .order_by(ChatMessage.created_at.desc())
        .limit(1)
    )


def mark_summarized(
    messages: list[ChatMessage],
    at: datetime,
) -> None:
    """把消息标记为已进入摘要；由调用方统一提交。"""
    for message in messages:
        message.summarized_at = at


async def delete_messages_before(
    session: AsyncSession,
    cutoff: datetime,
) -> int:
    """删除截止时间之前的聊天原文，返回删除条数。"""
    result = await session.execute(delete(ChatMessage).where(ChatMessage.created_at < cutoff))
    return int(result.rowcount or 0)


async def delete_sessions_before(
    session: AsyncSession,
    cutoff: datetime,
) -> int:
    """删除截止时间之前不再活跃的会话，返回删除条数。"""
    result = await session.execute(delete(ChatSession).where(ChatSession.last_active_at < cutoff))
    return int(result.rowcount or 0)
