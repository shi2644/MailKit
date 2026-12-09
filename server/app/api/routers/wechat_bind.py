"""小程序绑定/解绑服务号。"""

from __future__ import annotations

from fastapi import APIRouter, Depends
from shared.db.models import User
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import get_current_user
from app.core.db import get_db_session
from app.schemas.auth import MessageResponse
from app.schemas.wechat_bind import BindWeChatRequest, BindWeChatResponse
from app.services import wechat_bind_service

router = APIRouter(prefix="/wechat", tags=["wechat"])


@router.post("/bind", response_model=BindWeChatResponse)
async def bind_wechat(
    payload: BindWeChatRequest,
    user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_db_session),
) -> BindWeChatResponse:
    """用服务号发来的 6 位码绑定当前小程序用户。"""
    result = await wechat_bind_service.bind(session, user, payload.code)
    return BindWeChatResponse(
        bound=True,
        mp_openid=result.mp_openid,
        rebound=result.rebound,
    )


@router.post("/unbind", response_model=MessageResponse)
async def unbind_wechat(
    user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_db_session),
) -> MessageResponse:
    """解除当前用户与服务号的绑定。"""
    await wechat_bind_service.unbind(session, user)
    return MessageResponse(message="已解除服务号绑定")
