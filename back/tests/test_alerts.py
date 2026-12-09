"""管理后台告警页测试；使用临时 SQLite 数据库。"""

from __future__ import annotations

import asyncio
from collections.abc import AsyncIterator, Iterator
from datetime import UTC, datetime, timedelta

import pytest
from back.app.admin.server_status import ServerStatus, get_server_status
from back.app.core.db import get_session
from back.app.main import app
from fastapi.testclient import TestClient
from shared.db.models import Base, SelfCheckRun, SystemAlert
from sqlalchemy.ext.asyncio import (
    AsyncSession,
    async_sessionmaker,
    create_async_engine,
)
from sqlalchemy.pool import NullPool


@pytest.fixture
def alerts_client(tmp_path) -> Iterator[TestClient]:
    """带一条活动告警与一次自检记录的已登录客户端。"""
    url = f"sqlite+aiosqlite:///{tmp_path / 'alerts-test.db'}"
    engine = create_async_engine(url, poolclass=NullPool)
    factory = async_sessionmaker(engine, expire_on_commit=False)

    async def prepare() -> None:
        async with engine.begin() as connection:
            await connection.run_sync(Base.metadata.create_all)
        async with factory() as session:
            now = datetime.now(UTC)
            session.add(
                SelfCheckRun(
                    check_code="ingest_uid_lag",
                    status="ok",
                    summary="游标 2860 已是最新，无积压邮件",
                    checked_at=now - timedelta(minutes=3),
                )
            )
            session.add(
                SelfCheckRun(
                    check_code="ingest_uid_lag",
                    status="alert",
                    summary="有 3 封新邮件尚未拉取",
                )
            )
            session.add(
                SystemAlert(
                    id="alert-test-1",
                    check_code="ingest_uid_lag",
                    severity="critical",
                    title="邮件拉取 UID 核查",
                    detail="有 3 封新邮件尚未拉取（游标 2861，邮箱最大 UID 2930）",
                    status="active",
                    first_seen_at=now,
                    last_seen_at=now,
                )
            )
            await session.commit()

    asyncio.run(prepare())

    async def override_session() -> AsyncIterator[AsyncSession]:
        async with factory() as session:
            yield session

    app.dependency_overrides[get_session] = override_session
    client = TestClient(app, follow_redirects=False)
    response = client.post(
        "/admin/login",
        data={"email": "admin@example.com", "password": "test-password"},
    )
    assert response.status_code == 303

    yield client

    app.dependency_overrides.clear()
    asyncio.run(engine.dispose())


def test_alerts_page_shows_active_alert_and_check_meta(alerts_client) -> None:
    """活动告警与自检说明应同时出现在告警页。"""
    response = alerts_client.get("/admin/alerts")

    assert response.status_code == 200
    assert "邮件拉取 UID 核查" in response.text
    assert "有 3 封新邮件尚未拉取" in response.text
    assert "严重" in response.text
    assert "每 3 分钟" in response.text
    assert 'href="/admin/alerts/alert-test-1"' in response.text


def test_alert_detail_shows_full_content(alerts_client) -> None:
    """点击告警进入详情：展示完整内容、时间与该自检最近运行记录。"""
    response = alerts_client.get("/admin/alerts/alert-test-1")

    assert response.status_code == 200
    assert "有 3 封新邮件尚未拉取（游标 2861，邮箱最大 UID 2930）" in response.text
    assert "邮件拉取 UID 核查" in response.text
    assert "首次出现" in response.text
    assert "该自检最近运行记录" in response.text
    assert "游标 2860 已是最新" in response.text


def test_alert_detail_unknown_id_returns_404(db_client) -> None:
    """不存在的告警应返回 404。"""
    response = db_client.get("/admin/alerts/no-such-alert")

    assert response.status_code == 404


def test_alerts_page_empty_state_lists_checks(db_client) -> None:
    """没有告警时显示空状态，并仍列出已登记的自检说明。"""
    response = db_client.get("/admin/alerts")

    assert response.status_code == 200
    assert "当前没有活动告警" in response.text
    assert "邮件拉取 UID 核查" in response.text
    assert "游标落后" in response.text
    assert "尚未运行" in response.text


def test_alerts_page_shows_server_status(alerts_client) -> None:
    """服务器状态应展示 CPU、内存、存储与网络指标。"""
    gib = 1024**3

    async def fake_status() -> ServerStatus:
        return ServerStatus(
            available=True,
            error=None,
            cpu_count=2,
            cpu_percent=12.5,
            load_1=0.2,
            load_5=0.1,
            load_15=0.1,
            mem_total=8 * gib,
            mem_available=4 * gib,
            swap_total=0,
            swap_free=0,
            disk_total=100 * gib,
            disk_used=50 * gib,
            disk_free=50 * gib,
            net_rx_rate=1024,
            net_tx_rate=2048,
            sampled_at=datetime.now(UTC),
        )

    app.dependency_overrides[get_server_status] = fake_status
    try:
        response = alerts_client.get("/admin/alerts")
    finally:
        app.dependency_overrides.pop(get_server_status, None)

    assert response.status_code == 200
    assert "服务器状态" in response.text
    assert "12.5%" in response.text
    assert "50.0%" in response.text
    assert "4096.0 MB" in response.text
