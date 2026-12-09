"""反馈纠错闭环测试：三类纠正结构化落库并联动邮件状态。"""

from __future__ import annotations

import asyncio

from shared.db.models import Email, EmailFeedback
from sqlalchemy import select

from tests.helpers import auth_headers, register_user
from tests.test_emails import _bind, _seed


def test_feedback_requires_login(api) -> None:
    client, _ = api
    assert (
        client.post(
            "/emails/x/feedback",
            json={"feedback_type": "not_important"},
        ).status_code
        == 401
    )


def test_feedback_not_important_archives(api_factory) -> None:
    """「不重要」：归档 + 落库。"""
    client, sender, factory = api_factory
    tokens = register_user((client, sender), "fb1@example.com")
    headers = auth_headers(tokens)
    _bind(client, sender, headers, "fb1-box@example.com")
    email_id = asyncio.run(_seed(factory, "fb1-box@example.com"))

    response = client.post(
        f"/emails/{email_id}/feedback",
        json={"feedback_type": "not_important"},
        headers=headers,
    )
    assert response.status_code == 200
    assert response.json()["status"] == "archived"

    async def check() -> None:
        async with factory() as session:
            feedback = list(await session.scalars(select(EmailFeedback)))
            assert len(feedback) == 1
            assert feedback[0].feedback_type == "not_important"

    asyncio.run(check())


def test_feedback_important_restores(api_factory) -> None:
    """「很重要」：移回待处理（救援）+ 落库。"""
    client, sender, factory = api_factory
    tokens = register_user((client, sender), "fb2@example.com")
    headers = auth_headers(tokens)
    _bind(client, sender, headers, "fb2-box@example.com")
    email_id = asyncio.run(_seed(factory, "fb2-box@example.com"))

    response = client.post(
        f"/emails/{email_id}/feedback",
        json={"feedback_type": "important"},
        headers=headers,
    )
    assert response.json()["status"] == "pending"


def test_feedback_wrong_time_records_note(api_factory) -> None:
    """「时间错了」：仅落库（不改状态），note 存正确时间。"""
    client, sender, factory = api_factory
    tokens = register_user((client, sender), "fb3@example.com")
    headers = auth_headers(tokens)
    _bind(client, sender, headers, "fb3-box@example.com")
    email_id = asyncio.run(_seed(factory, "fb3-box@example.com"))

    async def before_status() -> str | None:
        async with factory() as session:
            email = await session.get(Email, email_id)
            return email.status if email else None

    original = asyncio.run(before_status())

    response = client.post(
        f"/emails/{email_id}/feedback",
        json={"feedback_type": "wrong_time", "note": "12月6日 18:00"},
        headers=headers,
    )
    assert response.status_code == 200
    assert response.json()["status"] == original

    async def check() -> None:
        async with factory() as session:
            feedback = list(await session.scalars(select(EmailFeedback)))
            assert len(feedback) == 1
            assert feedback[0].feedback_type == "wrong_time"
            assert feedback[0].note == "12月6日 18:00"

    asyncio.run(check())
