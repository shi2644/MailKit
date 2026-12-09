"""管理后台告警路由。"""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import HTMLResponse
from shared.contracts.self_checks import SELF_CHECK_META
from sqlalchemy.ext.asyncio import AsyncSession

from back.app.admin.auth import require_admin
from back.app.admin.repositories.alert_repository import AlertRepository
from back.app.admin.server_status import ServerStatus, get_server_status
from back.app.admin.templates import templates
from back.app.core.db import get_session

router = APIRouter()
repository = AlertRepository()


@router.get("/alerts", response_class=HTMLResponse)
async def alerts(
    request: Request,
    admin_email: str = Depends(require_admin),
    session: AsyncSession = Depends(get_session),
    server_status: ServerStatus = Depends(get_server_status),
) -> HTMLResponse:
    """渲染告警页：服务器状态 + 活动告警 + 各自检机制。"""
    active_alerts = await repository.list_active_alerts(session)
    latest_runs = await repository.latest_runs(session)
    active_by_code = {alert.check_code: alert for alert in active_alerts}

    checks = [
        {
            "meta": meta,
            "run": latest_runs.get(meta.code),
            "alert": active_by_code.get(meta.code),
        }
        for meta in SELF_CHECK_META.values()
    ]
    unknown_alerts = [
        alert
        for alert in active_alerts
        if alert.check_code not in SELF_CHECK_META
    ]

    return templates.TemplateResponse(
        request,
        "alerts.html",
        {
            "admin_email": admin_email,
            "active": "alerts",
            "checks": checks,
            "active_alerts": active_alerts,
            "unknown_alerts": unknown_alerts,
            "server": server_status,
        },
    )


@router.get("/alerts/{alert_id}", response_class=HTMLResponse)
async def alert_detail(
    request: Request,
    alert_id: str,
    admin_email: str = Depends(require_admin),
    session: AsyncSession = Depends(get_session),
) -> HTMLResponse:
    """渲染单条告警的详细内容与该自检的最近运行记录。"""
    alert = await repository.get_alert(session, alert_id)
    if alert is None:
        raise HTTPException(status_code=404, detail="告警不存在")

    runs = await repository.runs_for_check(session, alert.check_code)

    return templates.TemplateResponse(
        request,
        "alert_detail.html",
        {
            "admin_email": admin_email,
            "active": "alerts",
            "alert": alert,
            "meta": SELF_CHECK_META.get(alert.check_code),
            "runs": runs,
        },
    )
