"""当前用户资料业务规则。"""

from __future__ import annotations

from shared.db.models import User
from sqlalchemy.ext.asyncio import AsyncSession

from app.schemas.user import UserUpdateRequest


async def update_profile(
    session: AsyncSession,
    user: User,
    payload: UserUpdateRequest,
) -> User:
    """更新当前用户资料并提交。

    目前只允许修改姓名；未提交的字段保持不变。

    Args:
        session: 数据库会话。
        user: 当前登录用户。
        payload: 已校验的更新请求。

    Returns:
        更新后的用户。
    """
    if payload.display_name is not None:
        user.display_name = payload.display_name

    await session.commit()
    await session.refresh(user)
    return user
