"""单次/周期提醒订阅结构。"""

from __future__ import annotations

from datetime import datetime
from typing import Literal

from pydantic import BaseModel, Field


class SubscriptionCreate(BaseModel):
    """创建订阅。"""

    kind: Literal["event", "recurring"]
    title: str | None = Field(default=None, max_length=200)
    calendar_event_id: str | None = Field(default=None, max_length=36)
    rrule: Literal["daily", "weekly"] | None = None
    weekdays: list[int] | None = None
    time_of_day: str | None = Field(
        default=None, pattern=r"^([01]\d|2[0-3]):[0-5]\d$"
    )
    lead_minutes: int = Field(default=10, ge=0, le=43200)
    enabled: bool = True


class SubscriptionUpdate(BaseModel):
    """更新订阅。"""

    enabled: bool | None = None
    lead_minutes: int | None = Field(default=None, ge=0, le=43200)
    time_of_day: str | None = Field(
        default=None, pattern=r"^([01]\d|2[0-3]):[0-5]\d$"
    )
    weekdays: list[int] | None = None


class SubscriptionResponse(BaseModel):
    """返回给小程序的订阅。"""

    id: str
    kind: str
    title: str
    calendar_event_id: str | None
    rrule: str | None
    weekdays: list[int] | None
    time_of_day: str | None
    lead_minutes: int
    enabled: bool
    next_run_at: datetime | None
    last_run_at: datetime | None
