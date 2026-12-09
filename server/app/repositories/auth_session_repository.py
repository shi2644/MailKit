"""登录会话数据库读写。"""

from __future__ import annotations

from datetime import datetime

from shared.db.models import AuthSession
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession


async def create_auth_session(
    session: AsyncSession,
    user_id: str,
    refresh_token_hash: str,
    expires_at: datetime,
) -> AuthSession:
    """创建登录会话并刷新出主键。"""
    auth_session = AuthSession(
        user_id=user_id,
        refresh_token_hash=refresh_token_hash,
        expires_at=expires_at,
    )
    session.add(auth_session)
    await session.flush()
    return auth_session


async def get_session_by_refresh_hash(
    session: AsyncSession,
    refresh_token_hash: str,
) -> AuthSession | None:
    """按 refresh token 哈希查询会话。"""
    return await session.scalar(
        select(AuthSession).where(
            AuthSession.refresh_token_hash == refresh_token_hash
        )
    )


async def get_session_by_id(
    session: AsyncSession,
    session_id: str,
) -> AuthSession | None:
    """按会话 ID 查询会话。"""
    return await session.get(AuthSession, session_id)
