"""日历订阅请求/响应结构。"""

from __future__ import annotations

from pydantic import BaseModel, Field


class FeedEvent(BaseModel):
    """订阅源中的一条日程。"""

    uid: str = Field(min_length=1, max_length=100)
    title: str = Field(min_length=1, max_length=200)
    start: int
    end: int
    description: str = ""
    #: 日程类型，用于 ICS 的 CATEGORIES/COLOR。
    kind: str = "notice"
    location: str | None = None
    # 提前提醒分钟数；0 表示不提醒
    alarm_minutes: int = Field(default=10, ge=0, le=1440)
    # 多条提醒（分钟），存在时优先于 alarm_minutes
    alarms: list[int] | None = Field(default=None, max_length=5)


class CalendarFeedRequest(BaseModel):
    """上传当前日程快照。"""

    events: list[FeedEvent] = Field(default_factory=list, max_length=200)


class CalendarFeedResponse(BaseModel):
    """订阅地址。"""

    url: str
    token: str
