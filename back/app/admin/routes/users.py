"""管理后台用户路由。"""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from fastapi.responses import HTMLResponse
from sqlalchemy.ext.asyncio import AsyncSession

from back.app.admin.auth import require_admin
from back.app.admin.repositories.analytics_repository import AnalyticsRepository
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
PAGE_KEY = "users"

USER_FIELDS = {
    "email": "登录邮箱",
    "status": "账号状态",
    "personas": "角色画像",
    "counts": "邮箱/邮件数",
    "last_login": "最近登录",
}
USER_SORTS = {
    "created_at": "注册时间",
    "last_login_at": "最近登录",
    "login_email": "登录邮箱",
    "display_name": "姓名",
    "mailbox_count": "绑定邮箱数",
    "analysis_count": "邮件数",
}
DEFAULT_FIELDS = tuple(USER_FIELDS)
DEFAULT_SORT = "created_at"
DEFAULT_DESCENDING = True


@router.get("/users", response_class=HTMLResponse)
async def users(
    request: Request,
    q: str = "",
    fields: list[str] = Query(default=[]),
    sort: str = "",
    direction: str = Query(default="", alias="dir"),
    view: int = 0,
    view_reset: int = 0,
    admin_email: str = Depends(require_admin),
    session: AsyncSession = Depends(get_session),
) -> HTMLResponse:
    """渲染用户列表；字段与排序偏好保存在长期 Cookie。"""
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
            allowed_fields=USER_FIELDS,
            default_fields=DEFAULT_FIELDS,
            allowed_sorts=USER_SORTS,
            default_sort=DEFAULT_SORT,
            default_descending=DEFAULT_DESCENDING,
        )

    rows = await repository.list_users(
        session,
        q=q.strip() or None,
        sort=options.sort,
        descending=options.descending,
    )
    extra_columns = sum(
        1 for key in ("personas", "counts", "last_login") if key in options.fields
    )
    response = templates.TemplateResponse(
        request,
        "users.html",
        {
            "admin_email": admin_email,
            "rows": rows,
            "q": q,
            "active": "users",
            "view": options,
            "field_options": USER_FIELDS,
            "sort_options": USER_SORTS,
            "grid_columns": 3 + extra_columns,
        },
    )
    if preference is not None:
        save_view_preference(response, request, PAGE_KEY, preference)
    elif view_reset:
        clear_view_preference(response, request, PAGE_KEY)
    return response


@router.get("/users/{user_id}", response_class=HTMLResponse)
async def user_detail(
    request: Request,
    user_id: str,
    admin_email: str = Depends(require_admin),
    session: AsyncSession = Depends(get_session),
) -> HTMLResponse:
    """渲染用户详情。"""
    detail = await repository.get_user_detail(session, user_id)
    if detail is None:
        raise HTTPException(status_code=404, detail="用户不存在")

    return templates.TemplateResponse(
        request,
        "user_detail.html",
        {
            "admin_email": admin_email,
            "detail": detail,
            "active": "users",
        },
    )
