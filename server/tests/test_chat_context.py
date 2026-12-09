"""助手上下文、收尾与长期关注意图测试。"""

from __future__ import annotations

import asyncio
import json
from datetime import UTC, datetime

from shared.db.models import Email, Mailbox, ProfileFact
from sqlalchemy import select

from app.services import email_search, schedule_parser
from tests.helpers import auth_headers, register_user
from tests.test_emails import _bind


def _seed_lost_email(factory, address: str) -> None:
    async def seed() -> None:
        async with factory() as session:
            mailbox = await session.scalar(
                select(Mailbox).where(Mailbox.address == address)
            )
            assert mailbox is not None
            session.add(
                Email(
                    mailbox_id=mailbox.id,
                    provider_message_id="<lost@example.com>",
                    subject="失物认领通知",
                    sender_name="行政事务处",
                    sender_address="admin@example.com",
                    snippet="失物认领通知：充电线等物品待认领",
                    received_at=datetime(2026, 12, 7, 1, 0, tzinfo=UTC),
                    status="received",
                    body_text="失物认领通知：充电线等物品待认领",
                )
            )
            await session.commit()

    asyncio.run(seed())


def _seed_work_emails(factory, address: str, count: int = 5) -> None:
    async def seed() -> None:
        async with factory() as session:
            mailbox = await session.scalar(
                select(Mailbox).where(Mailbox.address == address)
            )
            assert mailbox is not None
            for index in range(count):
                session.add(
                    Email(
                        mailbox_id=mailbox.id,
                        provider_message_id=f"<work-{index}@example.com>",
                        subject=f"作业通知 {index + 1}",
                        sender_name="课程助教",
                        sender_address="ta@example.com",
                        snippet=f"第 {index + 1} 次作业提交说明",
                        received_at=datetime(2026, 12, 6, index, tzinfo=UTC),
                        status="received",
                        body_text=f"第 {index + 1} 次作业提交说明",
                    )
                )
            await session.commit()

    asyncio.run(seed())


def test_many_email_hits_show_top_three(api_factory) -> None:
    """结果过多时只展开前 3 封，并告诉用户还有多少。"""
    client, sender, factory = api_factory
    tokens = register_user((client, sender), "ctx-many@example.com")
    headers = auth_headers(tokens)
    _bind(client, sender, headers, "ctx-many-box@example.com")
    _seed_work_emails(factory, "ctx-many-box@example.com", 5)

    body = client.post(
        "/chat/command",
        json={"text": "作业邮件"},
        headers=headers,
    ).json()
    assert body["task"] == "email"
    assert body["affected"] == 5
    assert "先看最相关的 3 封" in body["message"]
    assert "还有 2 封" in body["message"]


def test_low_info_email_query_uses_context(api_factory, monkeypatch) -> None:
    """“查查邮件”要接着上一轮“充电线”查，而不是搜关键词“查查”。"""
    client, sender, factory = api_factory
    tokens = register_user((client, sender), "ctx-email@example.com")
    headers = auth_headers(tokens)
    _bind(client, sender, headers, "ctx-email-box@example.com")
    _seed_lost_email(factory, "ctx-email-box@example.com")

    async def fake_expand(text, context_text=""):
        assert "充电线" in context_text
        return ["失物", "失物认领", "充电线"]

    monkeypatch.setattr(email_search, "_expand_keywords", fake_expand)

    async def fake_chat(_settings, messages):
        system = messages[0]["content"]
        if "用户画像抽取器" in system:
            return json.dumps(
                {"facts": [], "updates": {}, "reply": "", "skip": True},
                ensure_ascii=False,
            )
        return "充电线丢了确实麻烦，要不要查查失物通知？"

    monkeypatch.setattr(schedule_parser, "_default_chat", fake_chat)

    first = client.post(
        "/chat/command",
        json={"text": "充电线 你能帮我想想办法吗"},
        headers=headers,
    ).json()
    response = client.post(
        "/chat/command",
        json={"text": "查查邮件", "session_id": first["session_id"]},
        headers=headers,
    )
    body = response.json()
    assert body["task"] == "email"
    assert body["affected"] >= 1
    assert "失物认领通知" in body["message"]


def test_email_query_fuzzy_fallback(api_factory) -> None:
    """“失物招领”要能找到“失物认领”；精确匹配失败后走保守模糊。"""
    client, sender, factory = api_factory
    tokens = register_user((client, sender), "ctx-fuzzy@example.com")
    headers = auth_headers(tokens)
    _bind(client, sender, headers, "ctx-fuzzy-box@example.com")
    _seed_lost_email(factory, "ctx-fuzzy-box@example.com")

    body = client.post(
        "/chat/command",
        json={"text": "有失物招领的邮件吗"},
        headers=headers,
    ).json()
    assert body["task"] == "email"
    assert body["affected"] >= 1
    assert "失物认领通知" in body["message"]


def test_bare_query_uses_context_instead_of_all_mail(
    api_factory, monkeypatch
) -> None:
    """“查一下”不能再返回最近 10 封；要接着上一轮“充电线”查。"""
    client, sender, factory = api_factory
    tokens = register_user((client, sender), "ctx-bare@example.com")
    headers = auth_headers(tokens)
    _bind(client, sender, headers, "ctx-bare-box@example.com")
    _seed_lost_email(factory, "ctx-bare-box@example.com")

    async def fake_expand(text, context_text=""):
        assert "充电线" in context_text
        return ["失物", "失物认领"]

    monkeypatch.setattr(email_search, "_expand_keywords", fake_expand)

    first = client.post(
        "/chat/command",
        json={"text": "充电线 你能帮我想想办法吗"},
        headers=headers,
    ).json()
    body = client.post(
        "/chat/command",
        json={"text": "查一下", "session_id": first["session_id"]},
        headers=headers,
    ).json()
    assert body["task"] == "email"
    assert body["affected"] >= 1
    assert "失物认领通知" in body["message"]


def test_short_ack_closes_without_follow_up(api_factory) -> None:
    """“收到”是收尾，不要追问“换什么关键词再查”。"""
    client, sender, _ = api_factory
    tokens = register_user((client, sender), "ctx-ack@example.com")
    headers = auth_headers(tokens)

    body = client.post(
        "/chat/command",
        json={"text": "收到"},
        headers=headers,
    ).json()
    assert body["task"] == "chat"
    assert "收到" in body["message"]
    assert "？" not in body["message"]
    assert "查一次" not in body["message"]


def test_monitor_intent_saves_preference(api_factory) -> None:
    """“留意考试作业邮件”是长期偏好，不是一次性查询。"""
    client, sender, factory = api_factory
    tokens = register_user((client, sender), "ctx-monitor@example.com")
    headers = auth_headers(tokens)

    body = client.post(
        "/chat/command",
        json={"text": "可以帮我留意一下最近的跟考试作业相关的邮件吗？有的话立刻告诉我。"},
        headers=headers,
    ).json()
    assert body["task"] == "monitor"
    assert "考试作业" in body["message"]

    async def check() -> list[str]:
        async with factory() as session:
            facts = list(
                await session.scalars(
                    select(ProfileFact).where(
                        ProfileFact.category == "preference",
                        ProfileFact.status == "active",
                    )
                )
            )
            return [str(fact.value) for fact in facts]

    values = asyncio.run(check())
    assert any("考试作业" in value for value in values)
