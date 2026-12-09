"""聊天助手路由：自然语言 CRUD 邮件与日程。"""

from __future__ import annotations

from fastapi import APIRouter, BackgroundTasks, Depends, Query
from shared.db.models import User
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import get_current_user
from app.core.db import get_db_session
from app.schemas.chat import (
    ChatCommandRequest,
    ChatCommandResponse,
    ChatHistoryResponse,
)
from app.services import chat_failure_service, chat_memory_service, chat_orchestrator

router = APIRouter(prefix="/chat", tags=["chat"])


@router.post("/command", response_model=ChatCommandResponse)
async def run_command(
    payload: ChatCommandRequest,
    background: BackgroundTasks,
    user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_db_session),
) -> ChatCommandResponse:
    """执行一条自然语言请求；破坏性操作需二次确认。"""
    try:
        response = await chat_orchestrator.orchestrate(
            session,
            user,
            payload.text,
            confirm=payload.confirm,
            session_id=payload.session_id,
            client_now=payload.client_now,
            timezone_offset_minutes=payload.timezone_offset_minutes,
        )
    except Exception as exc:  # noqa: BLE001 - 记录后继续抛出，保持原 5xx 行为
        await chat_failure_service.record_failure(
            user_id=user.id,
            session_id=payload.session_id,
            source="app",
            stage="orchestrate",
            request_text=payload.text,
            reason=f"{type(exc).__name__}: {exc}",
        )
        raise
    if not response.message.strip():
        await chat_failure_service.record_failure(
            user_id=user.id,
            session_id=response.session_id or payload.session_id,
            source="app",
            stage="empty_reply",
            request_text=payload.text,
            reason="empty assistant message",
        )
        response.message = "我这边没有生成有效回复，请换个说法或稍后再试。"
    # 闲聊轮次在响应后额外抽取画像，不阻塞回复。
    if response.task == "chat":
        background.add_task(
            chat_orchestrator.extract_profile_background,
            user.id,
            payload.text,
            response.message,
        )
    return response


@router.get("/history", response_model=ChatHistoryResponse)
async def get_history(
    session_id: str | None = Query(default=None, max_length=36),
    user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_db_session),
) -> ChatHistoryResponse:
    """返回最近会话的聊天记录；指定会话不属于当前用户时返回 404。"""
    return await chat_memory_service.get_history(session, user, session_id)
