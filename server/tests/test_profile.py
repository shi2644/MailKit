"""隐式画像测试：行为信号聚合为主题权重，不聊天询问。"""

from __future__ import annotations

import asyncio
from datetime import UTC, datetime

from shared.db.models import EmailAssessment, ProfileTopic
from sqlalchemy import select

from tests.helpers import auth_headers, register_user
from tests.test_emails import _bind, _seed


async def _seed_assessed_email(
    factory, address: str, topic: str
) -> str:
    """写一封带研判主题的邮件，返回邮件 ID。"""
    email_id = await _seed(factory, address)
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
                topics=[topic],
                assessed_at=datetime(2026, 11, 18, tzinfo=UTC),
            )
        )
        await session.commit()
    return email_id


def test_feedback_does_not_create_profile_topic(api_factory) -> None:
    """反馈不再自动生成关注主题（新推荐方案已停用行为主题）。"""
    client, sender, factory = api_factory
    tokens = register_user((client, sender), "pf1@example.com")
    headers = auth_headers(tokens)
    _bind(client, sender, headers, "pf1-box@example.com")
    email_id = asyncio.run(
        _seed_assessed_email(factory, "pf1-box@example.com", "scholarship")
    )

    response = client.post(
        f"/emails/{email_id}/feedback",
        json={"feedback_type": "not_important"},
        headers=headers,
    )
    assert response.status_code == 200

    async def check() -> None:
        async with factory() as session:
            rows = list(
                await session.scalars(
                    select(ProfileTopic).where(
                        ProfileTopic.topic_code == "scholarship"
                    )
                )
            )
            assert rows == []

    asyncio.run(check())


def test_important_feedback_does_not_create_profile_topic(api_factory) -> None:
    """重要反馈同样不再生成关注主题。"""
    client, sender, factory = api_factory
    tokens = register_user((client, sender), "pf2@example.com")
    headers = auth_headers(tokens)
    _bind(client, sender, headers, "pf2-box@example.com")
    email_id = asyncio.run(
        _seed_assessed_email(factory, "pf2-box@example.com", "career")
    )

    response = client.post(
        f"/emails/{email_id}/feedback",
        json={"feedback_type": "important"},
        headers=headers,
    )
    assert response.status_code == 200

    async def check() -> None:
        async with factory() as session:
            row = await session.scalar(
                select(ProfileTopic).where(ProfileTopic.topic_code == "career")
            )
            assert row is None

    asyncio.run(check())
