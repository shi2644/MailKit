"""共享数据库会话工厂。"""

from __future__ import annotations

from sqlalchemy.ext.asyncio import (
    AsyncEngine,
    AsyncSession,
    async_sessionmaker,
    create_async_engine,
)


def create_engine(database_url: str) -> AsyncEngine:
    """创建异步数据库引擎。

    Args:
        database_url: SQLAlchemy 异步 URL，例如 `postgresql+asyncpg://...`。

    Returns:
        AsyncEngine 实例。
    """
    return create_async_engine(database_url, pool_pre_ping=True)


def create_session_factory(
    engine: AsyncEngine,
) -> async_sessionmaker[AsyncSession]:
    """创建异步会话工厂。

    Args:
        engine: 数据库引擎。

    Returns:
        可用于依赖注入的会话工厂。
    """
    return async_sessionmaker(engine, expire_on_commit=False)
