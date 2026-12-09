"""注册、登录与令牌请求/响应结构。"""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field, field_validator

from app.core.validation import normalize_email


class EmailRequest(BaseModel):
    """包含邮箱字段的请求基类。"""

    email: str

    @field_validator("email")
    @classmethod
    def _validate_email(cls, value: str) -> str:
        return normalize_email(value)


class VerificationCodeRequest(EmailRequest):
    """请求注册或登录验证码。"""

    purpose: Literal["register", "login"]


class RegisterRequest(EmailRequest):
    """邮箱验证码注册。"""

    code: str = Field(pattern=r"^\d{6}$")
    display_name: str | None = Field(default=None, max_length=50)


class LoginRequest(EmailRequest):
    """邮箱验证码登录。"""

    code: str = Field(pattern=r"^\d{6}$")


class WeChatLoginRequest(BaseModel):
    """小程序 wx.login() 返回的临时 code。"""

    code: str = Field(min_length=1, max_length=128)


class RefreshTokenRequest(BaseModel):
    """刷新或退出登录时提交的 refresh token。"""

    refresh_token: str = Field(min_length=20, max_length=200)


class UserResponse(BaseModel):
    """返回给客户端的用户信息。"""

    id: str
    login_email: str | None
    display_name: str | None
    onboarding_state: str


class TokenResponse(BaseModel):
    """登录/注册/刷新成功后的令牌与用户信息。"""

    access_token: str
    refresh_token: str
    token_type: str = "bearer"
    expires_in: int
    user: UserResponse


class MessageResponse(BaseModel):
    """简单操作结果。"""

    message: str
