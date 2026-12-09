"""日程（待办）请求/响应结构。"""

from __future__ import annotations

from datetime import datetime
from typing import Literal

from pydantic import BaseModel, Field, field_validator, model_validator

# 时间统一用秒级 Unix 时间戳传输，避免客户端/服务端时区不一致。
MAX_TIMESTAMP = 4_102_444_800  # 2100-01-01 00:00:00 UTC

ScheduleUrgency = Literal["urgent", "soon", "week", "later"]
ScheduleKind = Literal[
    "exam",
    "payment",
    "academic",
    "assignment",
    "competition",
    "activity",
    "outdoor",
    "notice",
]


def _clean_title(value: str) -> str:
    """去掉首尾空白；空标题非法。"""
    value = value.strip()
    if not value:
        raise ValueError("日程标题不能为空")
    return value


class ScheduleCreate(BaseModel):
    """新建一条日程。"""

    title: str = Field(min_length=1, max_length=200)
    start: int = Field(ge=0, le=MAX_TIMESTAMP)
    end: int | None = Field(default=None, ge=0, le=MAX_TIMESTAMP)
    all_day: bool = False
    urgency: ScheduleUrgency = "week"
    kind: ScheduleKind = "notice"
    source: Literal["email", "manual"] = "manual"
    source_email_id: str | None = Field(default=None, max_length=36)
    location: str | None = Field(default=None, max_length=200)
    notes: str | None = Field(default=None, max_length=1000)
    reminders: list[int] | None = Field(default=None, max_length=5)

    @field_validator("title")
    @classmethod
    def _title(cls, value: str) -> str:
        return _clean_title(value)

    @model_validator(mode="after")
    def _check_window(self) -> ScheduleCreate:
        """结束时间必须晚于开始时间。"""
        if self.end is not None and self.end <= self.start:
            raise ValueError("结束时间必须晚于开始时间")
        return self


class ScheduleBatchCreate(BaseModel):
    """批量新建日程（添加日程页可能一次拆出多条）。"""

    items: list[ScheduleCreate] = Field(min_length=1, max_length=50)


class ScheduleUpdate(BaseModel):
    """更新日程；未提交的字段保持不变。"""

    title: str | None = Field(default=None, min_length=1, max_length=200)
    start: int | None = Field(default=None, ge=0, le=MAX_TIMESTAMP)
    end: int | None = Field(default=None, ge=0, le=MAX_TIMESTAMP)
    urgency: ScheduleUrgency | None = None
    notes: str | None = Field(default=None, max_length=1000)
    done: bool | None = None

    @field_validator("title")
    @classmethod
    def _title(cls, value: str | None) -> str | None:
        if value is None:
            return None
        return _clean_title(value)


class ScheduleResponse(BaseModel):
    """一条日程的完整信息。"""

    id: str
    title: str
    start: int
    end: int
    all_day: bool
    urgency: str
    kind: str
    status: str
    done: bool
    source: str
    source_email_id: str | None
    location: str | None
    notes: str | None
    reminders: list[int] | None
    created_at: datetime
    completed_at: datetime | None


class ScheduleListResponse(BaseModel):
    """当前用户的全部日程，按开始时间升序。"""

    items: list[ScheduleResponse]


class ScheduleParseRequest(BaseModel):
    """自然语言文本 → 日程 JSON。"""

    text: str = Field(min_length=1, max_length=2000)


class ParsedScheduleEvent(BaseModel):
    """skill 输出的单条日程。"""

    title: str = Field(min_length=1, max_length=50)
    #: 非全天为 ISO8601 日期时间；全天为 YYYY-MM-DD。
    start: str
    end: str | None = None
    all_day: bool = False
    location: str | None = None
    description: str | None = None
    timezone: str = "Asia/Shanghai"


class ScheduleParseResponse(BaseModel):
    """日程解析结果；没有可生成日程时 events 为空并给出 reason。"""

    events: list[ParsedScheduleEvent] = Field(default_factory=list)
    reason: str | None = None
