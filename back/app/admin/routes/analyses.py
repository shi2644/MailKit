"""管理后台邮件分析路由。"""

from __future__ import annotations

from datetime import date
from math import ceil

from fastapi import APIRouter, Depends, Form, HTTPException, Query, Request
from fastapi.responses import HTMLResponse, RedirectResponse
from sqlalchemy.ext.asyncio import AsyncSession

from back.app.admin.auth import require_admin
from back.app.admin.repositories.analytics_repository import (
    AnalysisFilters,
    AnalyticsRepository,
)
from back.app.admin.templates import templates
from back.app.admin.view_preferences import (
    ViewOptions,
    clear_view_preference,
    resolve_view_options,
    save_view_preference,
)
from back.app.core.db import get_session

router = APIRouter()
repository = AnalyticsRepository()
PAGE_SIZE = 50
PAGE_KEY = "analyses"

ANALYSIS_FIELDS = {
    "sender": "发件人",
    "user": "收件用户",
    "mailbox": "收件邮箱",
    "decision": "分流",
    "importance": "重要性",
    "urgency": "紧急性",
    "status": "邮件状态",
    "topics": "主题标签",
    "score": "评分",
    "time": "时间",
    "feedback": "用户反馈",
    "attachments": "附件",
    "archive_reason": "归档理由",
}
ANALYSIS_SORTS = {
    "received_at": "收件时间",
    "score": "重要性评分",
    "confidence": "置信度",
    "importance": "重要性",
    "decision": "分流结果",
    "subject": "主题",
    "sender": "发件人",
    "user": "用户",
}
DEFAULT_FIELDS = (
    "feedback",
    "attachments",
    "sender",
    "user",
    "mailbox",
    "decision",
    "urgency",
    "status",
    "score",
    "time",
)
DEFAULT_SORT = "received_at"
DEFAULT_DESCENDING = True


@router.get("/analyses", response_class=HTMLResponse)
async def analyses(
    request: Request,
    user_id: str | None = None,
    decision: str | None = None,
    importance: str | None = None,
    urgency: str | None = None,
    status: str | None = None,
    feedback: str | None = None,
    q: str | None = None,
    date_from: str | None = None,
    date_to: str | None = None,
    page: int = 1,
    fields: list[str] = Query(default=[]),
    sort: str = "",
    direction: str = Query(default="", alias="dir"),
    view: int = 0,
    view_reset: int = 0,
    admin_email: str = Depends(require_admin),
    session: AsyncSession = Depends(get_session),
) -> HTMLResponse:
    """渲染邮件分析列表；字段与排序偏好保存在长期 Cookie。"""
    if view_reset:
        options = ViewOptions(DEFAULT_FIELDS, DEFAULT_SORT, DEFAULT_DESCENDING)
        preference = None
    else:
        options, preference = resolve_view_options(
            request,
            PAGE_KEY,
            fields=fields,
            sort=sort,
            direction=direction,
            save=bool(view),
            allowed_fields=ANALYSIS_FIELDS,
            default_fields=DEFAULT_FIELDS,
            allowed_sorts=ANALYSIS_SORTS,
            default_sort=DEFAULT_SORT,
            default_descending=DEFAULT_DESCENDING,
        )

    current_page = max(1, page)
    filters = AnalysisFilters(
        user_id=user_id or None,
        decision=decision or None,
        importance=importance or None,
        urgency=urgency or None,
        status=status or None,
        feedback=feedback or None,
        q=q or None,
        date_from=_parse_date(date_from),
        date_to=_parse_date(date_to),
        limit=PAGE_SIZE,
        offset=(current_page - 1) * PAGE_SIZE,
        sort=options.sort,
        descending=options.descending,
    )
    items, total = await repository.list_analyses(session, filters)
    total_pages = max(1, ceil(total / PAGE_SIZE))

    response = templates.TemplateResponse(
        request,
        "analyses.html",
        {
            "admin_email": admin_email,
            "items": items,
            "total": total,
            "page": current_page,
            "total_pages": total_pages,
            "filters": filters,
            "active": "analyses",
            "view": options,
            "field_options": ANALYSIS_FIELDS,
            "sort_options": ANALYSIS_SORTS,
        },
    )
    if preference is not None:
        save_view_preference(response, request, PAGE_KEY, preference)
    elif view_reset:
        clear_view_preference(response, request, PAGE_KEY)
    return response


@router.get("/analyses/{email_id}", response_class=HTMLResponse)
async def analysis_detail(
    request: Request,
    email_id: str,
    saved: int = 0,
    annotation_error: str = "",
    evaluation_saved: int = 0,
    evaluation_error: str = "",
    admin_email: str = Depends(require_admin),
    session: AsyncSession = Depends(get_session),
) -> HTMLResponse:
    """渲染单封邮件的分析详情。"""
    detail = await repository.get_analysis_detail(session, email_id)
    if detail is None:
        raise HTTPException(status_code=404, detail="邮件不存在")

    return templates.TemplateResponse(
        request,
        "analysis_detail.html",
        {
            "admin_email": admin_email,
            "detail": detail,
            "active": "analyses",
            "annotation_saved": bool(saved),
            "annotation_error": annotation_error,
            "evaluation_saved": bool(evaluation_saved),
            "evaluation_error": evaluation_error,
        },
    )


@router.post(
    "/analyses/{email_id}/annotations",
    response_class=RedirectResponse,
    status_code=303,
    response_model=None,
)
async def create_analysis_annotation(
    email_id: str,
    suggestion: str = Form(..., max_length=4000),
    admin_email: str = Depends(require_admin),
    session: AsyncSession = Depends(get_session),
) -> RedirectResponse:
    """保存针对当前研判 JSON 的改进建议，并跳回详情锚点。"""
    text = suggestion.strip()
    if not text:
        return RedirectResponse(
            url=f"/admin/analyses/{email_id}?annotation_error=empty#annotations",
            status_code=303,
        )
    annotation = await repository.create_analysis_annotation(
        session, email_id, admin_email, text
    )
    if annotation is None:
        raise HTTPException(status_code=404, detail="邮件不存在")
    return RedirectResponse(
        url=f"/admin/analyses/{email_id}?saved=1#annotations",
        status_code=303,
    )


@router.post(
    "/analyses/{email_id}/evaluations",
    response_class=RedirectResponse,
    status_code=303,
    response_model=None,
)
async def create_analysis_evaluation(
    email_id: str,
    overall_rating: int = Form(..., ge=1, le=5),
    accuracy_rating: int = Form(..., ge=1, le=5),
    time_rating: int = Form(..., ge=1, le=5),
    reasoning_rating: int = Form(..., ge=1, le=5),
    tags: list[str] = Form(default=[]),
    comment: str = Form(default="", max_length=5000),
    admin_email: str = Depends(require_admin),
    session: AsyncSession = Depends(get_session),
) -> RedirectResponse:
    """保存管理员对 AI 推理流程的结构化评价。"""
    evaluation = await repository.create_analysis_evaluation(
        session,
        email_id,
        admin_email,
        overall_rating=overall_rating,
        ratings={
            "accuracy": accuracy_rating,
            "time": time_rating,
            "reasoning": reasoning_rating,
        },
        tags=tags,
        comment=comment,
    )
    if evaluation is None:
        raise HTTPException(status_code=404, detail="邮件不存在")
    return RedirectResponse(
        url=f"/admin/analyses/{email_id}?evaluation_saved=1#evaluation",
        status_code=303,
    )


def _parse_date(value: str | None) -> date | None:
    """解析 YYYY-MM-DD；非法值返回 None。"""
    if not value:
        return None
    try:
        return date.fromisoformat(value)
    except ValueError:
        return None
