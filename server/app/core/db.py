"""数据库引擎与会话依赖。"""

from __future__ import annotations

from collections.abc import AsyncIterator
from functools import lru_cache

from shared.db.session import create_engine, create_session_factory
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, async_sessionmaker

from app.core.config import settings


@lru_cache
def get_engine() -> AsyncEngine:
    """创建并缓存异步数据库引擎。"""
    return create_engine(settings.resolved_database_url)


@lru_cache
def get_session_factory() -> async_sessionmaker[AsyncSession]:
    """创建并缓存会话工厂。"""
    return create_session_factory(get_engine())


async def get_db_session() -> AsyncIterator[AsyncSession]:
    """提供请求级数据库会话。

    Yields:
        一个异步 SQLAlchemy 会话；请求结束后自动关闭。
    """
    factory = get_session_factory()
    async with factory() as session:
        yield session
