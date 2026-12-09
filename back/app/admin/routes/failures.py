"""管理后台：助手无法返回消息的异常记录。"""

from __future__ import annotations

from fastapi import APIRouter, Depends, Query, Request
from fastapi.responses import HTMLResponse
from sqlalchemy.ext.asyncio import AsyncSession

from back.app.admin.auth import require_admin
from back.app.admin.repositories.failure_repository import FailureAdminRepository
from back.app.admin.templates import templates
from back.app.core.db import get_session

router = APIRouter()
repository = FailureAdminRepository()

_SOURCES = ("app", "wechat")
_STAGES = (
    "orchestrate",
    "route",
    "handler",
    "empty_reply",
    "wechat_text",
    "wechat_voice",
    "wechat_api",
    "timeout",
)


@router.get("/failures", response_class=HTMLResponse)
async def failures(
    request: Request,
    source: str = Query(default=""),
    stage: str = Query(default=""),
    q: str = Query(default=""),
    admin_email: str = Depends(require_admin),
    session: AsyncSession = Depends(get_session),
) -> HTMLResponse:
    """渲染助手异常列表。"""
    source = source if source in _SOURCES else ""
    stage = stage if stage in _STAGES else ""
    rows = await repository.list_failures(
        session,
        source=source or None,
        stage=stage or None,
        q=q.strip() or None,
    )
    return templates.TemplateResponse(
        request,
        "failures.html",
        {
            "admin_email": admin_email,
            "active": "failures",
            "rows": rows,
            "source": source,
            "stage": stage,
            "q": q,
            "sources": _SOURCES,
            "stages": _STAGES,
        },
    )
