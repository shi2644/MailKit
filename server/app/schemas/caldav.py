"""CalDAV 自动同步的请求/响应结构。"""

from __future__ import annotations

from pydantic import BaseModel


class CalDavAccountResponse(BaseModel):
    """系统日历添加账户所需的信息。"""

    #: Radicale 服务器地址（手机端填写）。
    url: str
    username: str
    password: str
    #: 用户日历集合地址（部分客户端需要单独填写）。
    calendar_url: str


class CalDavSyncResponse(BaseModel):
    """一次手动同步的结果。"""

    synced: int
