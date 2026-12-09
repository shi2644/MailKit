"""管理后台助手异常页测试。"""

from __future__ import annotations

import asyncio

from back.app.main import app
from shared.db.models import AgentFailure


async def _seed_failure() -> str:
    async with app.state.test_session_factory() as session:
        row = AgentFailure(
            user_id="db-explorer-user",
            source="wechat",
            stage="empty_reply",
            request_text="帮我查邮件",
            reason="empty assistant message",
            detail="trace-id=test",
        )
        session.add(row)
        await session.commit()
        return row.id


def test_failure_page_renders(db_client) -> None:
    """异常页展示请求、来源、原因和详情。"""
    failure_id = asyncio.run(_seed_failure())
    response = db_client.get("/admin/failures")
    assert response.status_code == 200
    assert "助手异常" in response.text
    assert "帮我查邮件" in response.text
    assert "empty assistant message" in response.text
    assert "trace-id=test" in response.text
    assert failure_id in response.text


def test_failure_filters(db_client) -> None:
    """来源/阶段筛选生效。"""
    asyncio.run(_seed_failure())
    response = db_client.get(
        "/admin/failures", params={"source": "wechat", "stage": "empty_reply"}
    )
    assert response.status_code == 200
    assert "帮我查邮件" in response.text

    empty = db_client.get("/admin/failures", params={"source": "app"})
    assert empty.status_code == 200
    assert "帮我查邮件" not in empty.text
