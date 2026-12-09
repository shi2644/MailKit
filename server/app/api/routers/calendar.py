"""日历订阅路由。"""

from __future__ import annotations

from fastapi import APIRouter, Depends, Request
from fastapi.responses import PlainTextResponse
from shared.db.models import User
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import get_current_user
from app.core.db import get_db_session
from app.core.errors import NotFoundError
from app.schemas.caldav import CalDavAccountResponse, CalDavSyncResponse
from app.schemas.calendar_feed import CalendarFeedRequest, CalendarFeedResponse
from app.services import caldav_service, calendar_feed_service

router = APIRouter(prefix="/calendar", tags=["calendar"])


@router.post("/feed", response_model=CalendarFeedResponse)
async def sync_feed(
    payload: CalendarFeedRequest,
    request: Request,
    user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_db_session),
) -> CalendarFeedResponse:
    """保存日程快照并返回订阅地址。"""
    feed = await calendar_feed_service.upsert_feed(session, user, payload)
    base = str(request.base_url).rstrip("/")
    return CalendarFeedResponse(
        url=f"{base}/calendar/feed/{feed.token}.ics",
        token=feed.token,
    )


@router.get("/caldav", response_model=CalDavAccountResponse)
async def get_caldav_account(
    user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_db_session),
) -> CalDavAccountResponse:
    """读取或创建用户的 CalDAV 账户，供系统日历一次性添加。"""
    account, password = await caldav_service.get_or_create_account(session, user)
    # 首次打开即建好集合并写入当前日程；同步失败不影响账户展示。
    await caldav_service.sync_safely(session, user)
    return CalDavAccountResponse(
        url=caldav_service.public_base(),
        username=account.username,
        password=password,
        calendar_url=caldav_service.calendar_url(account.username),
    )


@router.post("/caldav/reset", response_model=CalDavAccountResponse)
async def reset_caldav_password(
    user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_db_session),
) -> CalDavAccountResponse:
    """重置 CalDAV 密码；旧密码立即失效。"""
    account, password = await caldav_service.reset_password(session, user)
    await caldav_service.sync_safely(session, user)
    return CalDavAccountResponse(
        url=caldav_service.public_base(),
        username=account.username,
        password=password,
        calendar_url=caldav_service.calendar_url(account.username),
    )


@router.post("/caldav/sync", response_model=CalDavSyncResponse)
async def sync_caldav(
    user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_db_session),
) -> CalDavSyncResponse:
    """把当前日程立即写入 CalDAV 集合。"""
    synced = await caldav_service.sync_user_calendar(session, user)
    return CalDavSyncResponse(synced=synced)


@router.get("/feed/{token}.ics")
async def get_feed(
    token: str,
    session: AsyncSession = Depends(get_db_session),
) -> PlainTextResponse:
    """返回 ICS 订阅内容。"""
    feed = await calendar_feed_service.get_feed_by_token(session, token)
    if feed is None:
        raise NotFoundError("订阅不存在")
    content = calendar_feed_service.build_ics(feed.payload or [])
    return PlainTextResponse(
        content,
        media_type="text/calendar; charset=utf-8",
        headers={"Cache-Control": "no-cache"},
    )
