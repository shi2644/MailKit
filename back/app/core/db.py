"""管理后台数据库依赖。"""

from __future__ import annotations

from collections.abc import AsyncIterator

from shared.db.session import create_engine, create_session_factory
from sqlalchemy.ext.asyncio import AsyncSession

from back.app.core.config import settings

engine = create_engine(settings.resolved_database_url)
SessionLocal = create_session_factory(engine)


async def get_session() -> AsyncIterator[AsyncSession]:
    """提供请求级数据库会话。

    Yields:
        一个异步 SQLAlchemy 会话；请求结束后自动关闭。
    """
    async with SessionLocal() as session:
        yield session
