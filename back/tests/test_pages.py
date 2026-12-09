"""概览与用户详情页的渲染测试（复用了邮件分析列表片段）。"""

from __future__ import annotations

import asyncio
from datetime import UTC, datetime

from back.app.admin.templates import templates
from back.app.main import app
from shared.db.models import Email, EmailAssessment, Mailbox


def test_admin_json_keeps_chinese() -> None:
    """后台 JSON 展示保留中文，不输出 \\uXXXX 转义。"""
    template = templates.env.from_string("{{ value|tojson }}")
    rendered = template.render(value={"raw": "截止时间：11月29日"})

    assert "截止时间" in rendered
    assert "\\u622a" not in rendered


def test_dashboard_renders(db_client) -> None:
    """概览页应正常渲染，不依赖邮件分析页的视图变量。"""
    response = db_client.get("/admin/")

    assert response.status_code == 200
    assert "运行概览" in response.text
    assert "活跃告警" in response.text
    assert "分析缓存" in response.text
    assert "今日新增" in response.text


def test_user_detail_renders(db_client) -> None:
    """用户详情页应正常渲染（最近邮件列表无 view 变量时用默认字段）。"""
    response = db_client.get("/admin/users/db-explorer-user")

    assert response.status_code == 200
    assert "最近邮件" in response.text


async def _seed_annotation_email() -> str:
    """写入一封带研判 JSON 的邮件，供标注表单测试使用。"""
    async with app.state.test_session_factory() as session:
        mailbox = Mailbox(
            user_id="db-explorer-user",
            provider="imap",
            address="annotation@example.com",
            status="active",
        )
        session.add(mailbox)
        await session.flush()
        email = Email(
            mailbox_id=mailbox.id,
            provider_message_id="<annotation@example.com>",
            subject="标注测试邮件",
            sender_name="老师",
            sender_address="teacher@example.com",
            received_at=datetime(2026, 11, 25, 1, 0, tzinfo=UTC),
            status="pending",
            body_text="请于周五前报名。",
        )
        session.add(email)
        await session.flush()
        session.add(
            EmailAssessment(
                email_id=email.id,
                importance="important",
                score=70,
                confidence=0.8,
                decision="push",
                summary="需要报名",
                why_text="有截止时间",
                analysis_json={
                    "schema_version": "0.5",
                    "guess": {"summary": "需要报名"},
                },
                model_version="test-model",
                prompt_version="email-analysis-0.5",
                status="success",
                assessed_at=datetime.now(UTC),
            )
        )
        await session.commit()
        return email.id


def test_analysis_annotation_form_saves_suggestion(db_client) -> None:
    """分析详情页可以提交改进建议，并在页面回显与 JSON 快照。"""
    email_id = asyncio.run(_seed_annotation_email())

    response = db_client.post(
        f"/admin/analyses/{email_id}/annotations",
        data={"suggestion": "times 把报名截止时间标成了活动时间。"},
    )

    assert response.status_code == 303
    assert "saved=1" in response.headers["location"]

    page = db_client.get(f"/admin/analyses/{email_id}")
    assert page.status_code == 200
    assert "分析改进建议" in page.text
    assert "times 把报名截止时间标成了活动时间。" in page.text
    assert "email-analysis-0.5" in page.text
    assert "查看标注时的 JSON 快照" in page.text


def test_analysis_annotation_rejects_empty_suggestion(db_client) -> None:
    """空白建议不写入，只返回错误提示。"""
    email_id = asyncio.run(_seed_annotation_email())

    response = db_client.post(
        f"/admin/analyses/{email_id}/annotations",
        data={"suggestion": "   "},
    )

    assert response.status_code == 303
    assert "annotation_error=empty" in response.headers["location"]
