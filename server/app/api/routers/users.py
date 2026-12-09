"""当前用户资料路由。"""

from __future__ import annotations

from fastapi import APIRouter, Depends
from shared.db.models import User
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import get_current_user
from app.core.db import get_db_session
from app.schemas.user import MeResponse, UserUpdateRequest
from app.services import user_service

router = APIRouter(prefix="/users", tags=["users"])


@router.get("/me", response_model=MeResponse)
async def get_me(user: User = Depends(get_current_user)) -> MeResponse:
    """返回当前登录用户的资料。"""
    return MeResponse.model_validate(user)


@router.patch("/me", response_model=MeResponse)
async def update_me(
    payload: UserUpdateRequest,
    user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_db_session),
) -> MeResponse:
    """更新当前用户资料（姓名）。"""
    updated = await user_service.update_profile(session, user, payload)
    return MeResponse.model_validate(updated)
