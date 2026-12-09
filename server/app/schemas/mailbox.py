"""邮箱绑定请求/响应结构。"""

from __future__ import annotations

from datetime import datetime

from pydantic import BaseModel, ConfigDict, Field, field_validator

from app.core.validation import normalize_email


class MailboxAddressRequest(BaseModel):
    """只包含邮箱地址的请求基类。"""

    address: str

    @field_validator("address")
    @classmethod
    def _validate_address(cls, value: str) -> str:
        return normalize_email(value)


class MailboxCodeRequest(MailboxAddressRequest):
    """请求绑定邮箱的验证码。"""


class MailboxBindRequest(MailboxAddressRequest):
    """提交验证码完成邮箱绑定。"""

    provider: str = Field(min_length=1, max_length=30)
    code: str = Field(pattern=r"^\d{6}$")


class MailboxResponse(BaseModel):
    """绑定邮箱信息。"""

    model_config = ConfigDict(from_attributes=True)

    id: str
    address: str
    provider: str
    auth_type: str
    status: str
    is_default: bool
    created_at: datetime


class MailboxListResponse(BaseModel):
    """当前用户的邮箱列表。"""

    items: list[MailboxResponse]


class BindingTestRequest(MailboxAddressRequest):
    """发起邮箱绑定测试。"""

    provider: str = Field(default="qq", min_length=1, max_length=30)
    # 邮箱尚未绑定时必须提供验证码；已绑定邮箱重测可不传。
    code: str | None = Field(default=None, pattern=r"^\d{6}$")


class BindingTestResponse(BaseModel):
    """绑定测试状态。"""

    model_config = ConfigDict(from_attributes=True)

    id: str
    address: str
    status: str
    forwarder_address: str | None
    expires_at: datetime
    succeeded_at: datetime | None
