"""Outlook 自动转发配置的请求/响应结构。"""

from __future__ import annotations

from datetime import datetime
from typing import Literal

from pydantic import BaseModel


class AutoForwardStartResponse(BaseModel):
    """设备码授权开始信息。"""

    flow_id: str
    user_code: str
    verification_uri: str
    expires_in: int
    interval: int
    message: str


class AutoForwardStatusResponse(BaseModel):
    """设备码授权与规则创建状态。"""

    status: Literal["pending", "succeeded", "failed", "expired"]
    message: str
    configured: bool = False
    account_email: str | None = None
    rule_id: str | None = None
    # 学校禁止用户自行同意时，把该链接发给学校 IT 审批
    needs_admin_consent: bool = False
    admin_consent_url: str | None = None


class AutoForwardStateResponse(BaseModel):
    """当前邮箱的自动转发配置状态。"""

    configured: bool
    account_email: str | None = None
    rule_id: str | None = None
    rule_name: str | None = None
    updated_at: datetime | None = None


class ForwardTargetResponse(BaseModel):
    """手动配置时使用的中心转发地址与自动配置可用性。"""

    address: str
    auto_forward_available: bool = False
