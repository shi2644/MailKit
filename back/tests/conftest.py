"""管理后台测试环境配置。"""

from __future__ import annotations

import asyncio
import os
from collections.abc import AsyncIterator, Iterator

# 测试必须使用独立配置，覆盖 compose/本机注入的真实管理员凭据。
os.environ["DATABASE_URL"] = "sqlite+aiosqlite:///:memory:"
os.environ["ADMIN_EMAIL"] = "admin@example.com"
os.environ["SESSION_SECRET"] = "x" * 32
os.environ["SESSION_HTTPS_ONLY"] = "false"

from back.app.core.security import hash_password  # noqa: E402

os.environ["ADMIN_PASSWORD_HASH"] = hash_password("test-password")

import pytest  # noqa: E402
from back.app.core.db import get_session  # noqa: E402
from back.app.main import app  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402
from shared.db.models import Base, User  # noqa: E402
from sqlalchemy.ext.asyncio import (  # noqa: E402
    AsyncSession,
    async_sessionmaker,
    create_async_engine,
)
from sqlalchemy.pool import NullPool  # noqa: E402


@pytest.fixture
def client() -> TestClient:
    """返回不自动跟随重定向的测试客户端。"""
    return TestClient(app, follow_redirects=False)


@pytest.fixture
def db_client(tmp_path) -> Iterator[TestClient]:
    """带临时 SQLite 数据库与已登录管理员会话的客户端。"""
    url = f"sqlite+aiosqlite:///{tmp_path / 'admin-test.db'}"
    engine = create_async_engine(url, poolclass=NullPool)
    factory = async_sessionmaker(engine, expire_on_commit=False)

    async def prepare() -> None:
        async with engine.begin() as connection:
            await connection.run_sync(Base.metadata.create_all)
        async with factory() as session:
            session.add(
                User(
                    id="db-explorer-user",
                    login_email="db-explorer@example.com",
                    display_name="数据库测试",
                    status="active",
                    onboarding_state="registered",
                )
            )
            session.add(
                User(
                    id="db-search-user",
                    login_email="unique-search@example.com",
                    display_name="独特搜索目标",
                    status="active",
                    onboarding_state="registered",
                )
            )
            await session.commit()

    asyncio.run(prepare())

    async def override_session() -> AsyncIterator[AsyncSession]:
        async with factory() as session:
            yield session

    app.dependency_overrides[get_session] = override_session
    # 个别测试需要直接写入邮件/研判数据，复用同一个临时库。
    app.state.test_session_factory = factory
    client = TestClient(app, follow_redirects=False)
    response = client.post(
        "/admin/login",
        data={"email": "admin@example.com", "password": "test-password"},
    )
    assert response.status_code == 303

    yield client

    app.dependency_overrides.clear()
    del app.state.test_session_factory
    asyncio.run(engine.dispose())
