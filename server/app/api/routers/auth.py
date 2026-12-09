"""注册、登录与令牌路由。"""

from __future__ import annotations

from fastapi import APIRouter, Depends, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.db import get_db_session
from app.schemas.auth import (
    LoginRequest,
    MessageResponse,
    RefreshTokenRequest,
    RegisterRequest,
    TokenResponse,
    VerificationCodeRequest,
    WeChatLoginRequest,
)
from app.services import auth_service, wechat_auth_service
from app.services.code_sender import VerificationCodeSender, get_code_sender

router = APIRouter(prefix="/auth", tags=["auth"])


@router.post(
    "/verification-codes",
    status_code=status.HTTP_202_ACCEPTED,
    response_model=MessageResponse,
)
async def request_verification_code(
    payload: VerificationCodeRequest,
    session: AsyncSession = Depends(get_db_session),
    sender: VerificationCodeSender = Depends(get_code_sender),
) -> MessageResponse:
    """发送注册或登录验证码。"""
    await auth_service.request_auth_code(
        session, sender, payload.email, payload.purpose
    )
    return MessageResponse(message="验证码已发送")


@router.post(
    "/register",
    status_code=status.HTTP_201_CREATED,
    response_model=TokenResponse,
)
async def register(
    payload: RegisterRequest,
    session: AsyncSession = Depends(get_db_session),
) -> TokenResponse:
    """邮箱验证码注册并返回令牌。"""
    return await auth_service.register(
        session,
        payload.email,
        payload.code,
        payload.display_name,
    )


@router.post("/login", response_model=TokenResponse)
async def login(
    payload: LoginRequest,
    session: AsyncSession = Depends(get_db_session),
) -> TokenResponse:
    """邮箱验证码登录并返回令牌。"""
    return await auth_service.login(session, payload.email, payload.code)


@router.post("/wechat/login", response_model=TokenResponse)
async def wechat_login(
    payload: WeChatLoginRequest,
    session: AsyncSession = Depends(get_db_session),
) -> TokenResponse:
    """小程序 wx.login() 一键登录/注册。"""
    return await wechat_auth_service.login_with_code(session, payload.code)


@router.post("/refresh", response_model=TokenResponse)
async def refresh_tokens(
    payload: RefreshTokenRequest,
    session: AsyncSession = Depends(get_db_session),
) -> TokenResponse:
    """轮换 refresh token 并返回新令牌。"""
    return await auth_service.refresh_tokens(session, payload.refresh_token)


@router.post("/logout", response_model=MessageResponse)
async def logout(
    payload: RefreshTokenRequest,
    session: AsyncSession = Depends(get_db_session),
) -> MessageResponse:
    """退出登录并撤销当前会话。"""
    await auth_service.logout(session, payload.refresh_token)
    return MessageResponse(message="已退出登录")
