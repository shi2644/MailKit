"""客户端告警上报结构。"""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field


class ClientAlertRequest(BaseModel):
    """小程序上报的异常。"""

    check_code: Literal["inbox_load_failure"] = "inbox_load_failure"
    detail: str = Field(default="", max_length=500)
