"""管理后台：聊天记录与内嵌 Agent 轨迹看板。"""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from fastapi.responses import HTMLResponse
from sqlalchemy.ext.asyncio import AsyncSession

from back.app.admin.auth import require_admin
from back.app.admin.repositories.chat_repository import ChatAdminRepository
from back.app.admin.templates import templates
from back.app.core.db import get_session

router = APIRouter()
repository = ChatAdminRepository()


@router.get("/chats", response_class=HTMLResponse)
async def chat_sessions(
    request: Request,
    q: str = "",
    admin_email: str = Depends(require_admin),
    session: AsyncSession = Depends(get_session),
) -> HTMLResponse:
    """渲染聊天会话列表。"""
    rows = await repository.list_sessions(session, q=q.strip() or None)
    return templates.TemplateResponse(
        request,
        "chats.html",
        {
            "admin_email": admin_email,
            "rows": rows,
            "q": q,
            "active": "chats",
        },
    )


@router.get("/chats/{session_id}", response_class=HTMLResponse)
async def chat_session_detail(
    request: Request,
    session_id: str,
    trace: str = Query(default=""),
    admin_email: str = Depends(require_admin),
    session: AsyncSession = Depends(get_session),
) -> HTMLResponse:
    """渲染单个会话：消息流 + 每轮 Agent 流程弹窗。"""
    detail = await repository.get_session_detail(session, session_id)
    if detail is None:
        raise HTTPException(status_code=404, detail="会话不存在")

    selected_trace_id = trace.strip() or None
    trace_ids = {
        message.trace.trace_id
        for message in detail.messages
        if message.trace is not None
    }
    if selected_trace_id not in trace_ids:
        selected_trace_id = None

    return templates.TemplateResponse(
        request,
        "chat_detail.html",
        {
            "admin_email": admin_email,
            "detail": detail,
            "selected_trace_id": selected_trace_id,
            "active": "chats",
        },
    )
