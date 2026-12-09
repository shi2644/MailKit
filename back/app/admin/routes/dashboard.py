"""管理后台仪表盘路由。"""

from __future__ import annotations

from fastapi import APIRouter, Depends, Request
from fastapi.responses import HTMLResponse
from sqlalchemy.ext.asyncio import AsyncSession

from back.app.admin.auth import require_admin
from back.app.admin.repositories.analytics_repository import AnalyticsRepository
from back.app.admin.templates import templates
from back.app.core.db import get_session

router = APIRouter()
repository = AnalyticsRepository()


@router.get("/", response_class=HTMLResponse)
async def dashboard(
    request: Request,
    admin_email: str = Depends(require_admin),
    session: AsyncSession = Depends(get_session),
) -> HTMLResponse:
    """渲染管理后台首页。"""
    stats = await repository.get_dashboard_stats(session)
    return templates.TemplateResponse(
        request,
        "dashboard.html",
        {"admin_email": admin_email, "stats": stats, "active": "dashboard"},
    )
