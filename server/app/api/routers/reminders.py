"""用户提醒设置与站内通知。"""

from __future__ import annotations

from fastapi import APIRouter, Depends, Query
from shared.db.models import User
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import get_current_user
from app.core.db import get_db_session
from app.schemas.reminder import (
    NotificationResponse,
    ReminderSettingsPayload,
    ReminderSettingsResponse,
)
from app.services import reminder_service

router = APIRouter(tags=["reminders"])


@router.get("/reminders/settings", response_model=ReminderSettingsResponse)
async def get_reminder_settings(
    user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_db_session),
) -> ReminderSettingsResponse:
    """读取当前用户的提醒偏好。"""
    settings = await reminder_service.get_settings(session, user)
    return ReminderSettingsResponse(
        enabled=settings.enabled,
        morning=settings.morning,
        evening=settings.evening,
        leads=settings.leads,
    )


@router.put("/reminders/settings", response_model=ReminderSettingsResponse)
async def update_reminder_settings(
    payload: ReminderSettingsPayload,
    user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_db_session),
) -> ReminderSettingsResponse:
    """保存提醒偏好。"""
    settings = reminder_service.ReminderSettings(
        enabled=payload.enabled,
        morning=payload.morning,
        evening=payload.evening,
        leads=payload.leads.model_dump(),
    )
    saved = await reminder_service.update_settings(session, user, settings)
    return ReminderSettingsResponse(
        enabled=saved.enabled,
        morning=saved.morning,
        evening=saved.evening,
        leads=saved.leads,
    )


@router.get("/notifications", response_model=list[NotificationResponse])
async def list_notifications(
    limit: int = Query(default=30, ge=1, le=100),
    user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_db_session),
) -> list[NotificationResponse]:
    """站内通知列表。"""
    notifications = await reminder_service.list_for_user(
        session, user, limit=limit
    )
    return [
        NotificationResponse(
            id=item.id,
            type=item.type,
            title=item.title,
            body=item.body,
            deeplink=item.deeplink,
            scheduled_at=item.scheduled_at,
            sent_at=item.sent_at,
            status=item.status,
        )
        for item in notifications
    ]
