"""小程序微信一键登录：code → openid/unionid → 本地用户与令牌。"""

from __future__ import annotations

import logging
from typing import Any

import httpx
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.core.errors import (
    ServiceUnavailableError,
    UnauthorizedError,
)
from app.repositories import user_repository
from app.schemas.auth import TokenResponse
from app.services import auth_service

logger = logging.getLogger(__name__)

WECHAT_SESSION_URL = "https://api.weixin.qq.com/sns/jscode2session"


async def fetch_mini_session(code: str) -> dict[str, Any]:
    """调用微信 jscode2session；测试中可 monkeypatch 此函数。"""
    app_id = settings.wechat_mini_app_id
    app_secret = settings.wechat_mini_app_secret.get_secret_value()
    if not app_id or not app_secret:
        raise ServiceUnavailableError("微信登录未配置")

    try:
        async with httpx.AsyncClient(timeout=10.0) as client:
            response = await client.get(
                WECHAT_SESSION_URL,
                params={
                    "appid": app_id,
                    "secret": app_secret,
                    "js_code": code,
                    "grant_type": "authorization_code",
                },
            )
            response.raise_for_status()
            return response.json()
    except (httpx.HTTPError, ValueError) as exc:
        logger.warning(
            "wechat_mini_session_failed", extra={"error_type": type(exc).__name__}
        )
        raise ServiceUnavailableError("微信登录暂时不可用，请稍后重试") from exc


async def login_with_code(
    session: AsyncSession,
    code: str,
) -> TokenResponse:
    """用 wx.login() 的 code 登录或注册。

    有 UnionID 时按 UnionID 合并；没有时先按小程序 openid 建用户，
    后续可在小程序里输入服务号绑定码完成身份打通。

    Raises:
        UnauthorizedError: code 无效。
        ServiceUnavailableError: 微信接口不可用 / 未配置。
    """
    data = await fetch_mini_session(code)
    errcode = int(data.get("errcode") or 0)
    if errcode:
        logger.info("wechat_mini_session_error", extra={"errcode": errcode})
        raise UnauthorizedError("微信登录失败，请重试")

    openid = str(data.get("openid") or "").strip()
    unionid = str(data.get("unionid") or "").strip() or None
    if not openid:
        raise UnauthorizedError("微信登录失败，请重试")

    # 没有 UnionID 也允许登录；身份由后续「绑定服务号」绑定码补齐。
    user = await user_repository.ensure_mini_user(
        session,
        openid=openid,
        unionid=unionid,
    )
    if user.status != "active":
        raise UnauthorizedError("账号不可用，请联系管理员")

    tokens = await auth_service.issue_tokens_for_user(session, user)
    await session.commit()
    return tokens
