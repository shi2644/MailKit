"""单次/周期提醒订阅路由。"""

from __future__ import annotations

from fastapi import APIRouter, Depends
from shared.db.models import User
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import get_current_user
from app.core.db import get_db_session
from app.schemas.auth import MessageResponse
from app.schemas.subscription import (
    SubscriptionCreate,
    SubscriptionResponse,
    SubscriptionUpdate,
)
from app.services import subscription_service

router = APIRouter(prefix="/subscriptions", tags=["subscriptions"])


def _response(sub) -> SubscriptionResponse:
    return SubscriptionResponse(**subscription_service.serialize(sub))


@router.get("", response_model=list[SubscriptionResponse])
async def list_subscriptions(
    user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_db_session),
) -> list[SubscriptionResponse]:
    subs = await subscription_service.list_for_user(session, user)
    return [_response(sub) for sub in subs]


@router.post("", response_model=SubscriptionResponse)
async def create_subscription(
    payload: SubscriptionCreate,
    user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_db_session),
) -> SubscriptionResponse:
    sub = await subscription_service.create(session, user, payload)
    return _response(sub)


@router.patch("/{subscription_id}", response_model=SubscriptionResponse)
async def update_subscription(
    subscription_id: str,
    payload: SubscriptionUpdate,
    user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_db_session),
) -> SubscriptionResponse:
    sub = await subscription_service.update(
        session, user, subscription_id, payload
    )
    return _response(sub)


@router.delete("/{subscription_id}", response_model=MessageResponse)
async def delete_subscription(
    subscription_id: str,
    user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_db_session),
) -> MessageResponse:
    await subscription_service.delete(session, user, subscription_id)
    return MessageResponse(message="订阅已删除")
