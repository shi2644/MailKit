"""搜索语义重排试点：服务单测 + 邮件查询集成。"""

from __future__ import annotations

import asyncio
import json
from datetime import UTC, datetime

from pydantic import SecretStr
from shared.db.models import Email, Mailbox
from sqlalchemy import select

from app.core.config import settings
from app.services import schedule_parser, search_rerank_service
from app.services.search_rerank_service import RerankResult, rerank
from tests.helpers import auth_headers, register_user
from tests.test_emails import _bind


def _seed_work_emails(factory, address: str) -> dict[str, str]:
    async def seed() -> dict[str, str]:
        async with factory() as session:
            mailbox = await session.scalar(
                select(Mailbox).where(Mailbox.address == address)
            )
            assert mailbox is not None
            created = []
            for index in (1, 2, 3):
                email = Email(
                    mailbox_id=mailbox.id,
                    provider_message_id=f"<rerank-{index}@example.com>",
                    subject=f"作业通知 {index}",
                    sender_name="课程助教",
                    sender_address="ta@example.com",
                    snippet=f"第 {index} 次作业提交说明",
                    received_at=datetime(2026, 12, 6, index, tzinfo=UTC),
                    status="received",
                    body_text=f"第 {index} 次作业提交说明",
                )
                session.add(email)
                created.append((index, email))
            await session.flush()
            ids = {
                f"作业通知 {index}": email.id
                for index, email in created
            }
            await session.commit()
            return ids

    return asyncio.run(seed())


def test_rerank_service_parses_scores(monkeypatch) -> None:
    """重排服务能解析分数、过滤未知 id，并按模型结果返回。"""
    monkeypatch.setattr(settings, "llm_api_key", SecretStr("test-key"))
    monkeypatch.setattr(settings, "search_rerank_enabled", True)

    async def fake_chat(_settings, messages, **kwargs):
        return json.dumps(
            {
                "results": [
                    {"id": "a", "score": 0.91, "match": True, "reason": "明确相关"},
                    {"id": "b", "score": 0.2, "match": False, "reason": "不相关"},
                    {"id": "unknown", "score": 0.99, "match": True, "reason": "忽略"},
                ]
            },
            ensure_ascii=False,
        )

    monkeypatch.setattr(schedule_parser, "_default_chat", fake_chat)
    results = asyncio.run(
        rerank(
            "失物招领",
            [
                {"id": "a", "type": "email", "title": "失物认领通知"},
                {"id": "b", "type": "email", "title": "招聘会"},
            ],
        )
    )
    assert results is not None
    assert [item.id for item in results] == ["a", "b"]
    assert results[0].score == 0.91
    assert results[0].match is True


def test_email_query_reranks_candidates(api_factory, monkeypatch) -> None:
    """邮件查询按语义重排后，只展示高置信命中。"""
    client, sender, factory = api_factory
    tokens = register_user((client, sender), "rerank-email@example.com")
    headers = auth_headers(tokens)
    _bind(client, sender, headers, "rerank-email-box@example.com")
    ids = _seed_work_emails(factory, "rerank-email-box@example.com")

    async def fake_rerank(query, candidates, **kwargs):
        return [
            RerankResult(
                id=ids["作业通知 2"],
                score=0.92,
                match=True,
                reason="作业提交说明",
            ),
            RerankResult(
                id=ids["作业通知 1"],
                score=0.2,
                match=False,
                reason="不相关",
            ),
            RerankResult(
                id=ids["作业通知 3"],
                score=0.2,
                match=False,
                reason="不相关",
            ),
        ]

    monkeypatch.setattr(search_rerank_service, "rerank", fake_rerank)
    body = client.post(
        "/chat/command",
        json={"text": "作业邮件"},
        headers=headers,
    ).json()
    assert body["task"] == "email"
    assert body["affected"] == 1
    assert "作业通知 2" in body["message"]
    assert "作业通知 1" not in body["message"]
    assert "按语义匹配排序" in body["message"]


def test_email_query_rerank_no_high_confidence(
    api_factory, monkeypatch
) -> None:
    """全部低置信时明确说没有匹配，不硬塞不相关邮件。"""
    client, sender, factory = api_factory
    tokens = register_user((client, sender), "rerank-none@example.com")
    headers = auth_headers(tokens)
    _bind(client, sender, headers, "rerank-none-box@example.com")
    ids = _seed_work_emails(factory, "rerank-none-box@example.com")

    async def fake_rerank(query, candidates, **kwargs):
        return [
            RerankResult(id=email_id, score=0.1, match=False, reason="不相关")
            for email_id in ids.values()
        ]

    monkeypatch.setattr(search_rerank_service, "rerank", fake_rerank)
    body = client.post(
        "/chat/command",
        json={"text": "作业邮件"},
        headers=headers,
    ).json()
    assert body["task"] == "email"
    assert body["affected"] == 0
    assert "没有找到高置信匹配" in body["message"]
