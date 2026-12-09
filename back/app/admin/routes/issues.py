"""管理后台：助手问题反馈列表、详情、处理与导出。"""

from __future__ import annotations

from datetime import UTC, datetime

from fastapi import APIRouter, Depends, Form, HTTPException, Query, Request
from fastapi.responses import HTMLResponse, JSONResponse, RedirectResponse
from sqlalchemy.ext.asyncio import AsyncSession

from back.app.admin.auth import require_admin
from back.app.admin.repositories.issue_repository import (
    ISSUE_STATUSES,
    IssueAdminRepository,
)
from back.app.admin.templates import templates
from back.app.core.db import get_session

router = APIRouter()
repository = IssueAdminRepository()

_STATUS_FILTERS = ("open", "resolved", "ignored", "all")


def _status_filter(value: str) -> str:
    """收敛状态筛选参数。"""
    return value if value in _STATUS_FILTERS else "open"


def _status_query(status: str) -> str | None:
    """把 all 转成不筛选。"""
    return None if status == "all" else status


@router.get("/issues", response_class=HTMLResponse)
async def issue_reports(
    request: Request,
    status: str = Query(default="open"),
    q: str = Query(default=""),
    admin_email: str = Depends(require_admin),
    session: AsyncSession = Depends(get_session),
) -> HTMLResponse:
    """渲染助手问题反馈列表。"""
    status = _status_filter(status)
    rows = await repository.list_reports(
        session,
        status=_status_query(status),
        q=q.strip() or None,
    )
    return templates.TemplateResponse(
        request,
        "issues.html",
        {
            "admin_email": admin_email,
            "rows": rows,
            "status": status,
            "q": q,
            "active": "issues",
            "status_options": _STATUS_FILTERS,
        },
    )


@router.get("/issues/export.json")
async def export_issue_reports(
    status: str = Query(default="all"),
    q: str = Query(default=""),
    admin_email: str = Depends(require_admin),
    session: AsyncSession = Depends(get_session),
) -> JSONResponse:
    """按当前筛选导出 JSON，供统一分析。"""
    del admin_email
    status = _status_filter(status)
    rows = await repository.list_reports(
        session,
        status=_status_query(status),
        q=q.strip() or None,
    )
    payload = {
        "exported_at": datetime.now(UTC).isoformat(),
        "status": status,
        "q": q,
        "count": len(rows),
        "reports": [
            {
                "id": row.id,
                "user_id": row.user_id,
                "user_label": row.user_label,
                "login_email": row.login_email,
                "session_id": row.session_id,
                "source": row.source,
                "issue_text": row.issue_text,
                "status": row.status,
                "admin_note": row.admin_note,
                "created_at": row.created_at.isoformat() if row.created_at else None,
                "resolved_at": (row.resolved_at.isoformat() if row.resolved_at else None),
                "summary": row.summary,
                "messages": row.messages,
                "trace": row.trace,
            }
            for row in rows
        ],
    }
    return JSONResponse(
        payload,
        headers={"Content-Disposition": 'attachment; filename="agent-issue-reports.json"'},
    )


@router.get("/issues/{report_id}", response_class=HTMLResponse)
async def issue_report_detail(
    request: Request,
    report_id: str,
    saved: str = Query(default=""),
    admin_email: str = Depends(require_admin),
    session: AsyncSession = Depends(get_session),
) -> HTMLResponse:
    """渲染单条反馈：问题原文、对话快照与上一轮轨迹。"""
    report = await repository.get_report(session, report_id)
    if report is None:
        raise HTTPException(status_code=404, detail="问题反馈不存在")
    return templates.TemplateResponse(
        request,
        "issue_detail.html",
        {
            "admin_email": admin_email,
            "report": report,
            "saved": bool(saved),
            "active": "issues",
            "status_options": ISSUE_STATUSES,
        },
    )


@router.post(
    "/issues/{report_id}",
    response_class=RedirectResponse,
    status_code=303,
    response_model=None,
)
async def update_issue_report(
    report_id: str,
    status: str = Form(default="open"),
    admin_note: str = Form(default="", max_length=4000),
    admin_email: str = Depends(require_admin),
    session: AsyncSession = Depends(get_session),
) -> RedirectResponse:
    """更新反馈处理状态与备注。"""
    del admin_email
    if status not in ISSUE_STATUSES:
        status = "open"
    updated = await repository.update_report(
        session,
        report_id,
        status=status,
        admin_note=admin_note,
    )
    if not updated:
        raise HTTPException(status_code=404, detail="问题反馈不存在")
    return RedirectResponse(url=f"/admin/issues/{report_id}?saved=1", status_code=303)
