"""Outlook 自动转发配置路由。"""

from __future__ import annotations

from fastapi import APIRouter, Depends
from shared.db.models import User
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import get_current_user
from app.core.db import get_db_session
from app.schemas.auto_forward import (
    AutoForwardStartResponse,
    AutoForwardStateResponse,
    AutoForwardStatusResponse,
)
from app.services import auto_forward_service
from app.services.microsoft_graph import (
    MicrosoftGraphClient,
    get_microsoft_client,
)

router = APIRouter(prefix="/mailboxes", tags=["auto-forward"])


@router.post(
    "/{mailbox_id}/auto-forward/start",
    response_model=AutoForwardStartResponse,
)
async def start_auto_forward(
    mailbox_id: str,
    user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_db_session),
    client: MicrosoftGraphClient = Depends(get_microsoft_client),
) -> AutoForwardStartResponse:
    """发起 Microsoft 设备码授权。"""
    return await auto_forward_service.start_flow(
        session, user, mailbox_id, client
    )


@router.get(
    "/{mailbox_id}/auto-forward/{flow_id}",
    response_model=AutoForwardStatusResponse,
)
async def poll_auto_forward(
    mailbox_id: str,
    flow_id: str,
    user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_db_session),
    client: MicrosoftGraphClient = Depends(get_microsoft_client),
) -> AutoForwardStatusResponse:
    """轮询授权状态并在成功时创建转发规则。"""
    return await auto_forward_service.poll_flow(
        session, user, mailbox_id, flow_id, client
    )


@router.get(
    "/{mailbox_id}/auto-forward",
    response_model=AutoForwardStateResponse,
)
async def get_auto_forward_state(
    mailbox_id: str,
    user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_db_session),
) -> AutoForwardStateResponse:
    """查看邮箱是否已完成自动转发配置。"""
    return await auto_forward_service.get_state(session, user, mailbox_id)
