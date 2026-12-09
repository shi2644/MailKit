"""管理后台会话与登录校验。"""

from __future__ import annotations

import secrets

from fastapi import Request
from fastapi.responses import RedirectResponse

from back.app.core.config import settings
from back.app.core.security import verify_password

SESSION_ADMIN_KEY = "admin_email"


class AdminAuthRequired(Exception):
    """未登录管理员访问受保护页面时抛出。"""


def require_admin(request: Request) -> str:
    """要求当前请求已登录管理员。

    Args:
        request: FastAPI 请求对象，需启用 SessionMiddleware。

    Returns:
        当前管理员邮箱。

    Raises:
        AdminAuthRequired: 会话中没有管理员身份。
    """
    email = request.session.get(SESSION_ADMIN_KEY)
    if not email:
        raise AdminAuthRequired()
    return str(email)


def authenticate(email: str, password: str) -> bool:
    """校验单管理员账号的邮箱和密码。

    Args:
        email: 登录邮箱。
        password: 明文密码。

    Returns:
        凭据正确返回 True。
    """
    email_matches = secrets.compare_digest(
        email.strip().lower(),
        settings.admin_email.strip().lower(),
    )
    if not email_matches:
        return False
    return verify_password(password, settings.admin_password_hash)


async def admin_auth_redirect(
    request: Request,
    exc: AdminAuthRequired,
) -> RedirectResponse:
    """把未登录访问重定向到登录页。"""
    del request, exc
    return RedirectResponse(url="/admin/login", status_code=303)
