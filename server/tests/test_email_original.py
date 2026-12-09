"""邮件原文 .eml / .text 兜底下载与原文 HTML 预算控制测试。"""

from __future__ import annotations

import asyncio
from datetime import UTC, datetime

from shared.db.models import Email, EmailAttachment, Mailbox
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
    """写入一封带正文与附件的邮件，返回邮件 ID。"""
    async with factory() as session:
        mailbox = await session.scalar(
            select(Mailbox).where(Mailbox.address == address)
        )
        assert mailbox is not None
        email = Email(
            mailbox_id=mailbox.id,
            provider_message_id="<seed@example.com>",
            subject="活动通知",
            sender_name="社团",
            sender_address="club@example.com",
            recipients=["me@example.com"],
            snippet="摘要",
            received_at=datetime(2026, 11, 18, 1, 0, tzinfo=UTC),
            status="received",
            has_attachments=True,
            body_text="这是完整正文。",
            body_html="<p>这是 HTML 正文。</p>",
        )
        session.add(email)
        await session.flush()
        session.add_all(
            [
                EmailAttachment(
                    email_id=email.id,
                    filename="报名表.pdf",
                    content_type="application/pdf",
                    size_bytes=4,
                    content=b"%PDF",
                ),
                EmailAttachment(
                    email_id=email.id,
                    filename="logo.png",
                    content_type="image/png",
                    content_id="logo@example.com",
                    size_bytes=4,
                    content=b"PNG1",
                ),
            ]
        )
        await session.commit()
        return email.id


def test_detail_can_skip_body_for_fast_first_paint(api_factory) -> None:
    """详情页可只取研判与附件元数据，跳过正文和图片内联。"""
    client, sender, factory = api_factory
    tokens = register_user((client, sender), "lazy@example.com")
    headers = auth_headers(tokens)
    _bind(client, sender, headers, "lazy-box@example.com")
    email_id = asyncio.run(_seed(factory, "lazy-box@example.com"))

    response = client.get(
        f"/emails/{email_id}?include_body=false", headers=headers
    )

    assert response.status_code == 200
    data = response.json()
    assert data["body_text"] == ""
    assert data["body_html"] == ""
    assert [item["filename"] for item in data["attachments"]] == [
        "报名表.pdf",
        "logo.png",
    ]


def test_original_eml_download_contains_full_content(api_factory) -> None:
    """.eml 兜底下载包含正文与附件，并带附件下载头。"""
    from email import message_from_bytes

    client, sender, factory = api_factory
    tokens = register_user((client, sender), "eml@example.com")
    headers = auth_headers(tokens)
    _bind(client, sender, headers, "eml-box@example.com")
    email_id = asyncio.run(_seed(factory, "eml-box@example.com"))

    response = client.get(f"/emails/{email_id}/original.eml", headers=headers)

    assert response.status_code == 200
    assert response.headers["content-type"].startswith("message/rfc822")
    assert response.headers["content-disposition"].startswith("attachment;")

    message = message_from_bytes(response.content)
    assert "club@example.com" in message["From"]
    assert message.get_payload(decode=True) is None  # multipart
    parts = {part.get_content_type(): part for part in message.walk()}
    assert "text/plain" in parts
    assert (
        parts["text/plain"].get_payload(decode=True).decode("utf-8").strip()
        == "这是完整正文。"
    )
    assert "text/html" in parts
    assert "这是 HTML 正文。" in (
        parts["text/html"].get_payload(decode=True).decode("utf-8")
    )
    filenames = [part.get_filename() for part in message.walk()]
    assert "报名表.pdf" in filenames
    assert "logo.png" in filenames
    content_ids = [part.get("Content-ID") for part in message.walk()]
    assert "<logo@example.com>" in content_ids


def test_original_text_download(api_factory) -> None:
    """纯文本兜底下载返回 text/plain 的完整正文。"""
    client, sender, factory = api_factory
    tokens = register_user((client, sender), "text@example.com")
    headers = auth_headers(tokens)
    _bind(client, sender, headers, "text-box@example.com")
    email_id = asyncio.run(_seed(factory, "text-box@example.com"))

    response = client.get(f"/emails/{email_id}/original.text", headers=headers)

    assert response.status_code == 200
    assert response.headers["content-type"].startswith("text/plain")
    assert response.headers["content-disposition"].startswith("attachment;")
    assert response.content.decode("utf-8") == "这是完整正文。"


def test_original_downloads_are_isolated_between_users(api_factory) -> None:
    """其他用户不能下载原文 .eml 与 .text。"""
    client, sender, factory = api_factory
    owner = register_user((client, sender), "owner2@example.com")
    owner_headers = auth_headers(owner)
    _bind(client, sender, owner_headers, "owner2-box@example.com")
    email_id = asyncio.run(_seed(factory, "owner2-box@example.com"))

    other = register_user((client, sender), "other2@example.com")
    other_headers = auth_headers(other)
    _bind(client, sender, other_headers, "other2-box@example.com")

    assert (
        client.get(
            f"/emails/{email_id}/original.eml", headers=other_headers
        ).status_code
        == 404
    )
    assert (
        client.get(
            f"/emails/{email_id}/original.text", headers=other_headers
        ).status_code
        == 404
    )


def test_oversized_inline_image_is_placeholder_and_visible_attachment(
    api_factory,
) -> None:
    """超预算内嵌图不内联为 data URI，且仍出现在附件列表中。"""
    from app.services.email_html import CID_INLINE_MAX_BYTES

    client, sender, factory = api_factory
    tokens = register_user((client, sender), "big@example.com")
    headers = auth_headers(tokens)
    _bind(client, sender, headers, "big-box@example.com")

    async def seed() -> str:
        async with factory() as session:
            mailbox = await session.scalar(
                select(Mailbox).where(Mailbox.address == "big-box@example.com")
            )
            assert mailbox is not None
            email = Email(
                mailbox_id=mailbox.id,
                provider_message_id="<big@example.com>",
                subject="大图邮件",
                sender_address="club@example.com",
                received_at=datetime(2026, 11, 18, 1, 0, tzinfo=UTC),
                body_text="正文",
                body_html='<img src="cid:big@example.com">',
            )
            session.add(email)
            await session.flush()
            session.add(
                EmailAttachment(
                    email_id=email.id,
                    filename="big.png",
                    content_type="image/png",
                    content_id="big@example.com",
                    size_bytes=CID_INLINE_MAX_BYTES + 1,
                    content=b"x" * (CID_INLINE_MAX_BYTES + 1),
                )
            )
            await session.commit()
            return email.id

    email_id = asyncio.run(seed())
    response = client.get(f"/emails/{email_id}", headers=headers)

    assert response.status_code == 200
    data = response.json()
    assert "data:image/png;base64," not in data["body_html"]
    assert "图片过大未内联显示" in data["body_html"]
    # 超预算图片必须能从附件列表拿到原图。
    assert [item["filename"] for item in data["attachments"]] == ["big.png"]


def test_small_inline_image_is_inlined_and_hidden_from_attachments(
    api_factory,
) -> None:
    """预算内的内嵌图正常内联，且不重复出现在附件列表。"""
    client, sender, factory = api_factory
    tokens = register_user((client, sender), "small@example.com")
    headers = auth_headers(tokens)
    _bind(client, sender, headers, "small-box@example.com")

    async def seed() -> str:
        async with factory() as session:
            mailbox = await session.scalar(
                select(Mailbox).where(Mailbox.address == "small-box@example.com")
            )
            assert mailbox is not None
            email = Email(
                mailbox_id=mailbox.id,
                provider_message_id="<small@example.com>",
                subject="小图邮件",
                sender_address="club@example.com",
                received_at=datetime(2026, 11, 18, 1, 0, tzinfo=UTC),
                body_text="正文",
                body_html='<img src="cid:small@example.com">',
            )
            session.add(email)
            await session.flush()
            session.add(
                EmailAttachment(
                    email_id=email.id,
                    filename="small.png",
                    content_type="image/png",
                    content_id="small@example.com",
                    size_bytes=4,
                    content=b"PNG1",
                )
            )
            await session.commit()
            return email.id

    email_id = asyncio.run(seed())
    response = client.get(f"/emails/{email_id}", headers=headers)

    assert response.status_code == 200
    data = response.json()
    assert "data:image/png;base64," in data["body_html"]
    assert data["attachments"] == []


def test_inline_image_total_budget_exhausted(monkeypatch) -> None:
    """总量预算耗尽后，后续内嵌图不再内联（单元级验证）。"""
    from app.services.email_html import (
        CID_INLINE_TOTAL_BYTES,
        oversized_cid_ids,
        render_original_html,
    )

    monkeypatch.setattr(
        "app.services.email_html.CID_INLINE_TOTAL_BYTES", 250
    )
    attachments = [
        _attachment(f"img{i}@example.com", b"x" * 100)
        for i in range(3)
    ]
    html = "".join(f'<img src="cid:img{i}@example.com">' for i in range(3))

    assert oversized_cid_ids(html, attachments) == {"img2@example.com"}
    rendered = render_original_html(html, attachments)
    assert rendered.count("data:image/png;base64,") == 2
    assert rendered.count("图片过大未内联显示") == 1
    assert CID_INLINE_TOTAL_BYTES == 1_000_000


def _attachment(content_id: str, content: bytes) -> EmailAttachment:
    """构造测试用内嵌图附件。"""
    return EmailAttachment(
        filename="image.png",
        content_type="image/png",
        content_id=content_id,
        size_bytes=len(content),
        content=content,
    )


def test_oversized_html_is_truncated(api_factory) -> None:
    """超长 HTML 正文被截断并附提示，接口仍正常返回。"""
    from app.services.email_html import HTML_MAX_CHARS

    client, sender, factory = api_factory
    tokens = register_user((client, sender), "long@example.com")
    headers = auth_headers(tokens)
    _bind(client, sender, headers, "long-box@example.com")

    async def seed() -> str:
        async with factory() as session:
            mailbox = await session.scalar(
                select(Mailbox).where(Mailbox.address == "long-box@example.com")
            )
            assert mailbox is not None
            email = Email(
                mailbox_id=mailbox.id,
                provider_message_id="<long@example.com>",
                subject="长邮件",
                sender_address="club@example.com",
                received_at=datetime(2026, 11, 18, 1, 0, tzinfo=UTC),
                body_text="正文",
                body_html="<p>" + "长" * (HTML_MAX_CHARS + 500) + "</p>",
            )
            session.add(email)
            await session.commit()
            return email.id

    email_id = asyncio.run(seed())
    response = client.get(f"/emails/{email_id}", headers=headers)

    assert response.status_code == 200
    html = response.json()["body_html"]
    assert len(html) < HTML_MAX_CHARS + 500
    assert "此处已截断" in html
