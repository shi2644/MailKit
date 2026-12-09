"""日程（待办）路由。"""

from __future__ import annotations

from fastapi import APIRouter, Depends, Query, status
from shared.db.models import User
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import get_current_user
from app.core.db import get_db_session
from app.schemas.auth import MessageResponse
from app.schemas.schedule import (
    ScheduleBatchCreate,
    ScheduleListResponse,
    ScheduleParseRequest,
    ScheduleParseResponse,
    ScheduleResponse,
    ScheduleUpdate,
)
from app.services import schedule_parser, schedule_service

router = APIRouter(prefix="/schedules", tags=["schedules"])


@router.get("", response_model=ScheduleListResponse)
async def list_schedules(
    start: int | None = Query(default=None, ge=0),
    end: int | None = Query(default=None, ge=0),
    user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_db_session),
) -> ScheduleListResponse:
    """列出当前用户的全部日程，可按时间窗口过滤。"""
    events = await schedule_service.list_schedules(session, user, start, end)
    return ScheduleListResponse(
        items=[schedule_service.serialize(event) for event in events]
    )


@router.post("/parse", response_model=ScheduleParseResponse)
async def parse_schedule_text(
    payload: ScheduleParseRequest,
    _user: User = Depends(get_current_user),
) -> ScheduleParseResponse:
    """按 schedule-json-extract skill 把自然语言解析成日程 JSON。"""
    return await schedule_parser.parse_schedule_text(payload.text)


@router.post(
    "",
    status_code=status.HTTP_201_CREATED,
    response_model=ScheduleListResponse,
)
async def create_schedules(
    payload: ScheduleBatchCreate,
    user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_db_session),
) -> ScheduleListResponse:
    """批量创建日程。"""
    events = await schedule_service.create_schedules(session, user, payload.items)
    return ScheduleListResponse(
        items=[schedule_service.serialize(event) for event in events]
    )


@router.patch("/{schedule_id}", response_model=ScheduleResponse)
async def update_schedule(
    schedule_id: str,
    payload: ScheduleUpdate,
    user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_db_session),
) -> ScheduleResponse:
    """更新日程或切换完成状态。"""
    event = await schedule_service.update_schedule(session, user, schedule_id, payload)
    return schedule_service.serialize(event)


@router.delete("/{schedule_id}", response_model=MessageResponse)
async def delete_schedule(
    schedule_id: str,
    user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_db_session),
) -> MessageResponse:
    """删除日程。"""
    await schedule_service.delete_schedule(session, user, schedule_id)
    return MessageResponse(message="日程已删除")
