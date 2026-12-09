"""FastAPI 依赖。"""

from __future__ import annotations

from fastapi import Depends
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from shared.db.models import User
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.db import get_db_session
from app.core.errors import UnauthorizedError
from app.services import auth_service

_bearer = HTTPBearer(auto_error=False)


async def get_current_user(
    credentials: HTTPAuthorizationCredentials | None = Depends(_bearer),
    session: AsyncSession = Depends(get_db_session),
) -> User:
    """从 Bearer 访问令牌解析当前用户。

    Args:
        credentials: Authorization: Bearer 头。
        session: 请求级数据库会话。

    Returns:
        当前登录用户。

    Raises:
        UnauthorizedError: 未携带令牌或令牌失效。
    """
    if credentials is None:
        raise UnauthorizedError("请先登录")
    return await auth_service.get_user_by_access_token(
        session, credentials.credentials
    )
