"""小程序绑定服务号的请求/响应。"""

from __future__ import annotations

from pydantic import BaseModel, Field


class BindWeChatRequest(BaseModel):
    """用户在服务号收到的 6 位绑定码。"""

    code: str = Field(pattern=r"^\d{6}$")


class BindWeChatResponse(BaseModel):
    """绑定结果。"""

    bound: bool
    mp_openid: str
    rebound: bool = False
