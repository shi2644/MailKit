"""用户画像路由：读取与手动更新。"""

from __future__ import annotations

from fastapi import APIRouter, Depends
from shared.db.models import User
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import get_current_user
from app.core.db import get_db_session
from app.schemas.profile import (
    HypothesisVerdictRequest,
    ProfileFactsRequest,
    ProfilePatchRequest,
    ProfileResponse,
)
from app.services import profile_service

router = APIRouter(prefix="/profile", tags=["profile"])


@router.get("", response_model=ProfileResponse)
async def get_profile(
    user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_db_session),
) -> ProfileResponse:
    """返回当前用户画像与采集进度。"""
    return await profile_service.serialize(session, user)


@router.patch("", response_model=ProfileResponse)
async def update_profile(
    payload: ProfilePatchRequest,
    user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_db_session),
) -> ProfileResponse:
    """局部更新画像；每次变更记录版本与 diff。"""
    return await profile_service.apply_patch(session, user, payload)


@router.post("/facts", response_model=ProfileResponse)
async def update_profile_facts(
    payload: ProfileFactsRequest,
    user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_db_session),
) -> ProfileResponse:
    """新增/更新画像事实，支持结束当前状态。"""
    return await profile_service.apply_fact_updates(
        session, user, payload, source="manual"
    )


@router.post("/hypotheses/{fact_id}", response_model=ProfileResponse)
async def resolve_profile_hypothesis(
    fact_id: str,
    payload: HypothesisVerdictRequest,
    user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_db_session),
) -> ProfileResponse:
    """确认或否认一条推断；确认后转为正式画像事实。"""
    return await profile_service.resolve_hypothesis(
        session, user, fact_id, payload.verdict
    )
