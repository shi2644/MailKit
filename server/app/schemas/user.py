"""当前用户资料请求/响应结构。"""

from __future__ import annotations

from datetime import datetime

from pydantic import BaseModel, ConfigDict, Field, field_validator


class UserUpdateRequest(BaseModel):
    """更新当前用户资料；未提交的字段保持不变。"""

    display_name: str | None = Field(default=None, max_length=50)

    @field_validator("display_name")
    @classmethod
    def _clean_display_name(cls, value: str | None) -> str | None:
        """去掉首尾空白；空字符串视为非法。"""
        if value is None:
            return None
        value = value.strip()
        if not value:
            raise ValueError("姓名不能为空")
        return value


class MeResponse(BaseModel):
    """当前登录用户的资料。"""

    model_config = ConfigDict(from_attributes=True)

    id: str
    login_email: str | None
    display_name: str | None
    avatar_url: str | None
    locale: str
    timezone: str
    onboarding_state: str
    created_at: datetime
