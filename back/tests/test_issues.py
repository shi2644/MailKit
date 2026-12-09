"""管理后台助手问题汇报页与处理流程测试。"""

from __future__ import annotations

import asyncio

from back.app.main import app
from shared.db.models import AgentIssueReport
from sqlalchemy import select


async def _seed_issue() -> str:
    """写入一条带对话快照的问题反馈。"""
    async with app.state.test_session_factory() as session:
        report = AgentIssueReport(
            user_id="db-explorer-user",
            source="app",
            issue_text="刚才把截止日期说错了，应该是后天。",
            status="open",
            context={
                "messages": [
                    {
                        "role": "user",
                        "text": "提醒我明天下午三点开会",
                        "task": None,
                        "action": None,
                        "created_at": "2026-12-07T08:00:00+00:00",
                    },
                    {
                        "role": "assistant",
                        "text": "好的，已安排在明天 15:00。",
                        "task": "calendar",
                        "action": "create",
                        "created_at": "2026-12-07T08:00:01+00:00",
                    },
                ],
                "summary": None,
                "trace": {
                    "task": "calendar",
                    "action": "create",
                    "route_source": "rule",
                    "reason": "规则命中：calendar/create",
                    "confidence": 0.9,
                    "llm_calls": [],
                },
                "captured_at": "2026-12-07T08:00:02+00:00",
            },
        )
        session.add(report)
        await session.commit()
        return report.id


def test_issue_report_list_and_detail(db_client) -> None:
    """列表与详情展示问题原文、对话快照和轨迹。"""
    report_id = asyncio.run(_seed_issue())

    listing = db_client.get("/admin/issues")
    assert listing.status_code == 200
    assert "助手问题汇报" in listing.text
    assert "刚才把截止日期说错了" in listing.text
    assert f'href="/admin/issues/{report_id}"' in listing.text

    detail = db_client.get(f"/admin/issues/{report_id}")
    assert detail.status_code == 200
    assert "刚才把截止日期说错了" in detail.text
    assert "提醒我明天下午三点开会" in detail.text
    assert "好的，已安排在明天 15:00。" in detail.text
    assert "规则命中：calendar/create" in detail.text


def test_issue_report_status_and_note(db_client) -> None:
    """可以标记处理状态并保存管理员备注。"""
    report_id = asyncio.run(_seed_issue())

    response = db_client.post(
        f"/admin/issues/{report_id}",
        data={"status": "resolved", "admin_note": "已合并到日期解析修正。"},
    )
    assert response.status_code == 303
    assert "saved=1" in response.headers["location"]

    page = db_client.get(f"/admin/issues/{report_id}")
    assert "已处理" in page.text
    assert "已合并到日期解析修正。" in page.text

    async def load() -> AgentIssueReport:
        async with app.state.test_session_factory() as session:
            report = await session.scalar(
                select(AgentIssueReport).where(AgentIssueReport.id == report_id)
            )
            assert report is not None
            return report

    report = asyncio.run(load())
    assert report.status == "resolved"
    assert report.admin_note == "已合并到日期解析修正。"
    assert report.resolved_at is not None


def test_issue_report_export_json(db_client) -> None:
    """导出接口返回当前筛选下的完整问题记录。"""
    report_id = asyncio.run(_seed_issue())

    response = db_client.get("/admin/issues/export.json", params={"status": "all"})

    assert response.status_code == 200
    assert "attachment" in response.headers["content-disposition"]
    payload = response.json()
    assert payload["count"] == 1
    assert payload["reports"][0]["id"] == report_id
    assert payload["reports"][0]["issue_text"].startswith("刚才把截止日期")
    assert payload["reports"][0]["messages"][1]["text"] == "好的，已安排在明天 15:00。"


def test_issue_report_not_found(db_client) -> None:
    """不存在的问题反馈返回 404。"""
    assert db_client.get("/admin/issues/not-exist").status_code == 404


def test_issue_report_detail_saved_at_is_optional(db_client) -> None:
    """详情页正常渲染首次访问（无 saved 参数）。"""
    report_id = asyncio.run(_seed_issue())
    response = db_client.get(f"/admin/issues/{report_id}")
    assert response.status_code == 200
    assert "处理记录" in response.text
    assert "保存处理结果" in response.text
