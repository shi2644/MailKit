"""邮件列表与详情接口测试。"""

from __future__ import annotations

import asyncio
from datetime import UTC, datetime

from shared.db.models import (
    CalendarEvent,
    Email,
    EmailAction,
    EmailAssessment,
    EmailAttachment,
    Mailbox,
)
from sqlalchemy import select

from tests.helpers import auth_headers, register_user


def _bind(client, sender, headers, address: str) -> None:
    """为当前用户绑定一个转发邮箱。"""
    response = client.post(
        "/mailboxes/verification-codes",
        json={"address": address},
        headers=headers,
    )
    assert response.status_code == 202
    code = sender.latest(address, "bind_mailbox")
    response = client.post(
        "/mailboxes",
        json={"address": address, "provider": "qq", "code": code},
        headers=headers,
    )
    assert response.status_code == 201


async def _seed(factory, address: str) -> str:
    """写入两封邮件与一个附件，返回最新邮件的 ID。"""
    async with factory() as session:
        mailbox = await session.scalar(
            select(Mailbox).where(Mailbox.address == address)
        )
        assert mailbox is not None
        older = Email(
            mailbox_id=mailbox.id,
            provider_message_id="<older@example.com>",
            subject="较早邮件",
            sender_name="老师",
            sender_address="teacher@example.com",
            snippet="较早的摘要",
            received_at=datetime(2026, 11, 17, 1, 0, tzinfo=UTC),
            status="received",
            body_text="较早邮件正文",
        )
        latest = Email(
            mailbox_id=mailbox.id,
            provider_message_id="<latest@example.com>",
            subject="最新邮件",
            sender_name="社团",
            sender_address="club@example.com",
            snippet="最新的摘要",
            received_at=datetime(2026, 11, 18, 1, 0, tzinfo=UTC),
            status="received",
            has_attachments=True,
            body_text="最新邮件正文",
        )
        session.add_all([older, latest])
        await session.flush()
        session.add(
            EmailAttachment(
                email_id=latest.id,
                filename="通知.pdf",
                content_type="application/pdf",
                size_bytes=2048,
                content=b"pdf",
            )
        )
        await session.commit()
        return latest.id


def test_emails_require_login(api) -> None:
    """未登录不能读取邮件。"""
    client, _ = api
    assert client.get("/emails").status_code == 401
    assert client.get("/emails/any").status_code == 401


def test_list_and_detail_return_real_mail(api_factory) -> None:
    """列表按收件时间倒序，详情包含正文与附件元数据。"""
    client, sender, factory = api_factory
    tokens = register_user((client, sender), "owner@example.com")
    headers = auth_headers(tokens)
    _bind(client, sender, headers, "owner-box@example.com")
    latest_id = asyncio.run(_seed(factory, "owner-box@example.com"))

    response = client.get("/emails", headers=headers)
    assert response.status_code == 200
    body = response.json()
    assert body["total"] == 2
    assert [item["subject"] for item in body["items"]] == ["最新邮件", "较早邮件"]
    assert body["items"][0]["mailbox_address"] == "owner-box@example.com"
    assert body["items"][0]["sender_name"] == "社团"

    detail = client.get(f"/emails/{latest_id}", headers=headers)
    assert detail.status_code == 200
    data = detail.json()
    assert data["body_text"] == "最新邮件正文"
    assert data["snippet"] == "最新的摘要"
    attachment = data["attachments"][0]
    assert attachment["filename"] == "通知.pdf"
    assert attachment["content_type"] == "application/pdf"
    assert attachment["size_bytes"] == 2048

    download = client.get(
        f"/emails/{latest_id}/attachments/{attachment['id']}",
        headers=headers,
    )
    assert download.status_code == 200
    assert download.content == b"pdf"
    assert "application/pdf" in download.headers["content-type"]
    assert download.headers["content-disposition"].startswith("inline;")


def test_emails_are_isolated_between_users(api_factory) -> None:
    """不能读取其他用户的邮件。"""
    client, sender, factory = api_factory
    owner = register_user((client, sender), "owner@example.com")
    owner_headers = auth_headers(owner)
    _bind(client, sender, owner_headers, "owner-box@example.com")
    email_id = asyncio.run(_seed(factory, "owner-box@example.com"))

    other = register_user((client, sender), "other@example.com")
    other_headers = auth_headers(other)
    _bind(client, sender, other_headers, "other-box@example.com")

    assert client.get("/emails", headers=other_headers).json()["items"] == []
    assert (
        client.get(f"/emails/{email_id}", headers=other_headers).status_code == 404
    )

    attachment_id = client.get(f"/emails/{email_id}", headers=owner_headers).json()[
        "attachments"
    ][0]["id"]
    assert (
        client.get(
            f"/emails/{email_id}/attachments/{attachment_id}",
            headers=other_headers,
        ).status_code
        == 404
    )


async def _seed_analysis_email(factory, address: str) -> str:
    """写入一封带 AI 研判 JSON 与内嵌图片的邮件。"""
    async with factory() as session:
        mailbox = await session.scalar(
            select(Mailbox).where(Mailbox.address == address)
        )
        assert mailbox is not None
        email = Email(
            mailbox_id=mailbox.id,
            provider_message_id="<analysis@example.com>",
            subject="讲座通知",
            sender_name="Longfeng Forum",
            sender_address="lf@cuhk.edu.cn",
            snippet="讲座摘要",
            received_at=datetime(2026, 11, 23, 1, 0, tzinfo=UTC),
            status="pending",
            body_text="讲座正文",
            body_html=(
                '<p>请看图片</p><img src="cid:img1@example.com">'
                "<script>alert(1)</script>"
            ),
            analysis_json={
                "schema_version": "0.5",
                "guess": {
                    "summary": "通知一场讲座",
                    "precautions": ["到场要求：请提前 15 分钟"],
                },
            },
        )
        session.add(email)
        await session.flush()
        session.add_all(
            [
                EmailAttachment(
                    email_id=email.id,
                    filename="poster.png",
                    content_type="image/png",
                    content_id="img1@example.com",
                    size_bytes=4,
                    content=b"PNG1",
                ),
                EmailAttachment(
                    email_id=email.id,
                    filename="notice.pdf",
                    content_type="application/pdf",
                    size_bytes=4,
                    content=b"%PDF",
                ),
            ]
        )
        await session.commit()
        return email.id


def test_email_detail_returns_analysis_and_original_html(api_factory) -> None:
    """详情包含 AI 研判 JSON 与可渲染的原文 HTML（cid 图片已内联）。"""
    client, sender, factory = api_factory
    tokens = register_user((client, sender), "html@example.com")
    headers = auth_headers(tokens)
    _bind(client, sender, headers, "html-box@example.com")
    email_id = asyncio.run(_seed_analysis_email(factory, "html-box@example.com"))

    response = client.get(f"/emails/{email_id}", headers=headers)

    assert response.status_code == 200
    data = response.json()
    assert data["analysis"]["guess"]["summary"] == "通知一场讲座"
    assert data["analysis_summary"] == "通知一场讲座"
    html = data["body_html"]
    assert "data:image/png;base64," in html
    assert "cid:img1@example.com" not in html
    assert "<script>" not in html
    assert "max-width:100%" in html
    # 正文引用的内嵌图不作为附件；真正的 PDF 仍返回。
    assert [item["filename"] for item in data["attachments"]] == ["notice.pdf"]
    assert data["has_attachments"] is True


def test_email_actions_update_status(api_factory) -> None:
    """归档与重要操作会更新邮件状态并记录动作。"""
    client, sender, factory = api_factory
    tokens = register_user((client, sender), "action@example.com")
    headers = auth_headers(tokens)
    _bind(client, sender, headers, "action-box@example.com")
    email_id = asyncio.run(_seed(factory, "action-box@example.com"))

    archived = client.post(
        f"/emails/{email_id}/actions",
        json={"action": "archive"},
        headers=headers,
    )
    assert archived.status_code == 200
    assert archived.json()["status"] == "archived"

    important = client.post(
        f"/emails/{email_id}/actions",
        json={"action": "important"},
        headers=headers,
    )
    assert important.status_code == 200
    assert important.json()["status"] == "pending"

    async def check() -> None:
        async with factory() as session:
            email = await session.get(Email, email_id)
            actions = list(await session.scalars(select(EmailAction)))
            assert email is not None
            assert email.status == "pending"
            assert [item.action for item in actions] == ["archive", "important"]

    asyncio.run(check())


def test_email_todo_creates_schedule(api_factory) -> None:
    """待办操作：标记待处理并按研判时间自动建日程（幂等）。"""
    client, sender, factory = api_factory
    tokens = register_user((client, sender), "todo@example.com")
    headers = auth_headers(tokens)
    _bind(client, sender, headers, "todo-box@example.com")
    email_id = asyncio.run(_seed(factory, "todo-box@example.com"))

    async def set_analysis() -> None:
        async with factory() as session:
            email = await session.get(Email, email_id)
            assert email is not None
            email.analysis_json = {
                "guess": {
                    "schedule_summary": "宿舍网络续费",
                    "times": [
                        {
                            "kind": "point",
                            "type": "payment",
                            "start_date": "2026-12-05",
                            "start_time": "23:59",
                            "end_date": None,
                            "end_time": None,
                            "raw": "",
                            "confidence": 0.95,
                        },
                        {
                            "kind": "point",
                            "type": "event",
                            "start_date": "2026-12-20",
                            "start_time": "10:00",
                            "end_date": None,
                            "end_time": None,
                            "raw": "",
                            "confidence": 0.6,
                        },
                    ],
                }
            }
            await session.commit()

    asyncio.run(set_analysis())

    response = client.post(
        f"/emails/{email_id}/actions",
        json={"action": "todo"},
        headers=headers,
    )
    assert response.status_code == 200
    assert response.json()["status"] == "pending"

    # 幂等：再次 todo 不重复建日程。
    client.post(
        f"/emails/{email_id}/actions",
        json={"action": "todo"},
        headers=headers,
    )

    async def check() -> None:
        async with factory() as session:
            events = list(
                await session.scalars(
                    select(CalendarEvent).where(
                        CalendarEvent.source_email_id == email_id
                    )
                )
            )
            # 只有高置信度（≥0.9）的缴费截止时间建日程。
            assert len(events) == 1
            assert events[0].title == "【缴费】宿舍网络续费"
            assert events[0].kind == "payment"
            assert events[0].source == "email"

    asyncio.run(check())


def test_email_snooze_and_restore(api_factory) -> None:
    """不提醒与撤销：snooze → snoozed，restore → pending。"""
    client, sender, factory = api_factory
    tokens = register_user((client, sender), "snooze@example.com")
    headers = auth_headers(tokens)
    _bind(client, sender, headers, "snooze-box@example.com")
    email_id = asyncio.run(_seed(factory, "snooze-box@example.com"))

    snoozed = client.post(
        f"/emails/{email_id}/actions",
        json={"action": "snooze"},
        headers=headers,
    )
    assert snoozed.status_code == 200
    assert snoozed.json()["status"] == "snoozed"

    restored = client.post(
        f"/emails/{email_id}/actions",
        json={"action": "restore"},
        headers=headers,
    )
    assert restored.status_code == 200
    assert restored.json()["status"] == "pending"


def test_email_list_includes_decision(api_factory) -> None:
    """列表返回分流决策，供前端「简报」页签过滤非重要邮件。"""
    client, sender, factory = api_factory
    tokens = register_user((client, sender), "decision@example.com")
    headers = auth_headers(tokens)
    _bind(client, sender, headers, "decision-box@example.com")
    email_id = asyncio.run(_seed(factory, "decision-box@example.com"))

    async def set_decision() -> None:
        async with factory() as session:
            session.add(
                EmailAssessment(
                    email_id=email_id,
                    importance="normal",
                    score=40,
                    confidence=0.8,
                    decision="digest",
                    urgency="later",
                    urgency_score=0.0,
                    assessed_at=datetime(2026, 11, 18, tzinfo=UTC),
                )
            )
            await session.commit()

    asyncio.run(set_decision())

    response = client.get("/emails", headers=headers)
    assert response.status_code == 200
    items = response.json()["items"]
    target = next(item for item in items if item["id"] == email_id)
    assert target["decision"] == "digest"
