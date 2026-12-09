"""提醒偏好、站内通知与提醒投递结构。"""

from __future__ import annotations

from datetime import datetime

from pydantic import BaseModel, Field


class ReminderLeads(BaseModel):
    """按重要程度配置提前分钟数。"""

    urgent: list[int] = Field(default_factory=lambda: [4320, 1440, 120])
    important: list[int] = Field(default_factory=lambda: [1440, 60, 10])
    normal: list[int] = Field(default_factory=lambda: [10])


class ReminderSettingsPayload(BaseModel):
    """用户提醒设置。"""

    enabled: bool = True
    morning: str = Field(default="08:00", pattern=r"^([01]\d|2[0-3]):[0-5]\d$")
    evening: str = Field(default="21:00", pattern=r"^([01]\d|2[0-3]):[0-5]\d$")
    leads: ReminderLeads = Field(default_factory=ReminderLeads)


class ReminderSettingsResponse(BaseModel):
    """返回给小程序/前端的提醒设置。"""

    enabled: bool
    morning: str
    evening: str
    leads: ReminderLeads


class NotificationResponse(BaseModel):
    """站内通知。"""

    id: str
    type: str
    title: str
    body: str
    deeplink: str | None
    scheduled_at: datetime | None
    sent_at: datetime | None
    status: str


class ReminderDeliveryResponse(BaseModel):
    """服务号适配器需要投递的通知。"""

    id: str
    type: str
    title: str
    body: str
    scheduled_at: datetime
    mp_openid: str | None
    deeplink: str | None


class NotificationAckRequest(BaseModel):
    """投递结果；deferred 表示额度不足，保留队列稍后重试。"""

    status: str = Field(pattern=r"^(sent|failed|suppressed|deferred)$")
    reason: str | None = Field(default=None, max_length=100)
