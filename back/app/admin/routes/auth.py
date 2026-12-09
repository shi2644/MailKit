"""管理后台登录/退出路由。"""

from __future__ import annotations

from fastapi import APIRouter, Form, Request
from fastapi.responses import HTMLResponse, RedirectResponse

from back.app.admin.auth import SESSION_ADMIN_KEY, authenticate
from back.app.admin.templates import templates

router = APIRouter()


@router.get("/login", response_class=HTMLResponse)
async def login_page(request: Request) -> HTMLResponse:
    """渲染登录页；已登录则回到仪表盘。"""
    if request.session.get(SESSION_ADMIN_KEY):
        return RedirectResponse(url="/admin/", status_code=303)
    return templates.TemplateResponse(request, "login.html", {"error": ""})


@router.post("/login", response_class=HTMLResponse, response_model=None)
async def login_submit(
    request: Request,
    email: str = Form(...),
    password: str = Form(...),
) -> HTMLResponse | RedirectResponse:
    """校验登录表单。"""
    if not authenticate(email, password):
        return templates.TemplateResponse(
            request,
            "login.html",
            {"error": "邮箱或密码不正确"},
            status_code=401,
        )

    request.session.clear()
    request.session[SESSION_ADMIN_KEY] = email.strip().lower()
    return RedirectResponse(url="/admin/", status_code=303)


@router.get("/logout")
async def logout(request: Request) -> RedirectResponse:
    """清空会话并回到登录页。"""
    request.session.clear()
    return RedirectResponse(url="/admin/login", status_code=303)
