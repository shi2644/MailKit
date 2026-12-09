"""画像推断：行为假设生成、用户确认/否认与对话闭环。"""

from __future__ import annotations

import asyncio
import json
from datetime import UTC, datetime, timedelta

from pydantic import SecretStr
from shared.db.models import Email, EmailAssessment, Mailbox, ProfileFact, User
from sqlalchemy import select

from app.scripts.infer_profile_hypotheses import infer_hypotheses
from app.services import chat_orchestrator, schedule_parser
from tests.helpers import auth_headers, register_user
from tests.test_emails import _bind


async def _seed_competitive_emails(factory, address: str, count: int = 3) -> list[str]:
    """写入若干比赛类活动邮件与研判结果，返回邮件 ID。"""
    async with factory() as session:
        mailbox = await session.scalar(select(Mailbox).where(Mailbox.address == address))
        assert mailbox is not None
        now = datetime.now(UTC)
        ids: list[str] = []
        emails = []
        for index in range(count):
            email = Email(
                mailbox_id=mailbox.id,
                provider_message_id=f"<race-{index}@example.com>",
                subject=f"校园定向越野比赛 {index}",
                sender_name="体育部",
                sender_address="sports@example.com",
                snippet="比赛报名通知",
                received_at=now - timedelta(days=index + 1),
                status="received",
                body_text="比赛报名通知",
            )
            emails.append(email)
        session.add_all(emails)
        await session.flush()
        for index, email in enumerate(emails):
            ids.append(email.id)
            session.add(
                EmailAssessment(
                    email_id=email.id,
                    importance="normal",
                    score=40,
                    confidence=0.8,
                    decision="digest",
                    urgency="later",
                    urgency_score=0.0,
                    topics=["life"],
                    analysis_json={
                        "schema_version": "0.7",
                        "source": {},
                        "overall_confidence": 0.8,
                        "guess": {
                            "is_event": True,
                            "interest_points": {
                                "category": "竞赛",
                                "tags": ["比赛", f"定向越野{index}"],
                            },
                        },
                    },
                    assessed_at=now,
                )
            )
        await session.commit()
        return ids


def _user_id(factory, email: str) -> str:
    """读取测试用户 ID。"""

    async def run() -> str:
        async with factory() as session:
            user = await session.scalar(select(User).where(User.login_email == email))
            assert user is not None
            return user.id

    return asyncio.run(run())


def _run_inference(factory, email: str) -> int:
    """对指定用户执行一次推断。"""

    async def run() -> int:
        async with factory() as session:
            user = await session.scalar(select(User).where(User.login_email == email))
            assert user is not None
            return await infer_hypotheses(session, user)

    return asyncio.run(run())


def _fact_status(factory, fact_id: str) -> str | None:
    """读取事实当前状态。"""

    async def run() -> str | None:
        async with factory() as session:
            fact = await session.get(ProfileFact, fact_id)
            return fact.status if fact else None

    return asyncio.run(run())


def test_inference_creates_hypothesis(api_factory) -> None:
    """连续比赛邮件未加日程时生成待确认推断，画像接口可见。"""
    client, sender, factory = api_factory
    tokens = register_user((client, sender), "hyp1@example.com")
    headers = auth_headers(tokens)
    _bind(client, sender, headers, "hyp1-box@example.com")
    asyncio.run(_seed_competitive_emails(factory, "hyp1-box@example.com"))

    assert _run_inference(factory, "hyp1@example.com") == 1

    response = client.get("/profile", headers=headers)
    assert response.status_code == 200
    body = response.json()
    assert len(body["hypotheses"]) == 1
    hypothesis = body["hypotheses"][0]
    assert hypothesis["status"] == "hypothesis"
    assert hypothesis["source"] == "inference"
    assert "比赛" in hypothesis["value"]["label"]
    assert body["current_states"] == []
    # 已有推断时不重复生成。
    assert _run_inference(factory, "hyp1@example.com") == 0


def test_inference_skips_when_participated(api_factory) -> None:
    """至少一封比赛邮件加入日程时不生成推断。"""
    client, sender, factory = api_factory
    tokens = register_user((client, sender), "hyp2@example.com")
    headers = auth_headers(tokens)
    _bind(client, sender, headers, "hyp2-box@example.com")
    ids = asyncio.run(_seed_competitive_emails(factory, "hyp2-box@example.com"))

    async def link_calendar() -> None:
        from shared.db.models import CalendarEvent

        async with factory() as session:
            user = await session.scalar(select(User).where(User.login_email == "hyp2@example.com"))
            assert user is not None
            session.add(
                CalendarEvent(
                    user_id=user.id,
                    title="定向越野比赛",
                    start_at=datetime.now(UTC) + timedelta(days=3),
                    end_at=datetime.now(UTC) + timedelta(days=3, hours=2),
                    all_day=False,
                    source="email",
                    source_email_id=ids[0],
                )
            )
            await session.commit()

    asyncio.run(link_calendar())
    assert _run_inference(factory, "hyp2@example.com") == 0


def test_reject_hypothesis_via_api(api_factory) -> None:
    """否认推断后不再出现在画像里，且 60 天内不重复生成。"""
    client, sender, factory = api_factory
    tokens = register_user((client, sender), "hyp3@example.com")
    headers = auth_headers(tokens)
    _bind(client, sender, headers, "hyp3-box@example.com")
    asyncio.run(_seed_competitive_emails(factory, "hyp3-box@example.com"))
    _run_inference(factory, "hyp3@example.com")
    fact_id = client.get("/profile", headers=headers).json()["hypotheses"][0]["id"]

    response = client.post(
        f"/profile/hypotheses/{fact_id}",
        json={"verdict": "reject"},
        headers=headers,
    )
    assert response.status_code == 200
    body = response.json()
    assert body["hypotheses"] == []
    assert _fact_status(factory, fact_id) == "rejected"
    assert _run_inference(factory, "hyp3@example.com") == 0


def test_confirm_hypothesis_becomes_state(api_factory) -> None:
    """确认推断后进入当前状态，来源标记为 confirmed。"""
    client, sender, factory = api_factory
    tokens = register_user((client, sender), "hyp4@example.com")
    headers = auth_headers(tokens)
    _bind(client, sender, headers, "hyp4-box@example.com")
    asyncio.run(_seed_competitive_emails(factory, "hyp4-box@example.com"))
    _run_inference(factory, "hyp4@example.com")
    fact_id = client.get("/profile", headers=headers).json()["hypotheses"][0]["id"]

    response = client.post(
        f"/profile/hypotheses/{fact_id}",
        json={"verdict": "confirm"},
        headers=headers,
    )
    assert response.status_code == 200
    body = response.json()
    assert body["hypotheses"] == []
    assert len(body["current_states"]) == 1
    assert body["current_states"][0]["source"] == "confirmed"
    assert _fact_status(factory, fact_id) == "active"


def test_resolve_hypothesis_scoped_to_owner(api_factory) -> None:
    """不能确认或否认其他用户的推断。"""
    client, sender, factory = api_factory
    tokens = register_user((client, sender), "hyp5a@example.com")
    headers = auth_headers(tokens)
    _bind(client, sender, headers, "hyp5a-box@example.com")
    asyncio.run(_seed_competitive_emails(factory, "hyp5a-box@example.com"))
    _run_inference(factory, "hyp5a@example.com")
    fact_id = client.get("/profile", headers=headers).json()["hypotheses"][0]["id"]

    other = register_user((client, sender), "hyp5b@example.com")
    response = client.post(
        f"/profile/hypotheses/{fact_id}",
        json={"verdict": "reject"},
        headers=auth_headers(other),
    )
    assert response.status_code == 404
    assert _fact_status(factory, fact_id) == "hypothesis"


def test_chat_short_reply_resolves_hypothesis(api_factory) -> None:
    """有待确认推断时，“对，最近挺忙”直接确认，不经过规则/模型路由。"""
    client, sender, factory = api_factory
    tokens = register_user((client, sender), "hyp6@example.com")
    headers = auth_headers(tokens)
    _bind(client, sender, headers, "hyp6-box@example.com")
    asyncio.run(_seed_competitive_emails(factory, "hyp6-box@example.com"))
    _run_inference(factory, "hyp6@example.com")
    fact_id = client.get("/profile", headers=headers).json()["hypotheses"][0]["id"]

    response = client.post(
        "/chat/command",
        json={"text": "对，最近确实挺忙的"},
        headers=headers,
    )
    assert response.status_code == 200
    body = response.json()
    assert body["intent"] == "profile_hypothesis"
    assert "记下了" in body["message"]
    assert _fact_status(factory, fact_id) == "active"


def test_chat_reject_reply_resolves_hypothesis(api_factory) -> None:
    """否认短句把推断标记为 rejected。"""
    client, sender, factory = api_factory
    tokens = register_user((client, sender), "hyp7@example.com")
    headers = auth_headers(tokens)
    _bind(client, sender, headers, "hyp7-box@example.com")
    asyncio.run(_seed_competitive_emails(factory, "hyp7-box@example.com"))
    _run_inference(factory, "hyp7@example.com")
    fact_id = client.get("/profile", headers=headers).json()["hypotheses"][0]["id"]

    response = client.post(
        "/chat/command",
        json={"text": "不对，我挺想参加的"},
        headers=headers,
    )
    assert response.status_code == 200
    assert _fact_status(factory, fact_id) == "rejected"


def test_background_extracts_profile_from_chat(api_factory, monkeypatch) -> None:
    """闲聊轮次在后台抽取画像事实。"""
    client, sender, factory = api_factory
    register_user((client, sender), "hyp8@example.com")
    user_id = _user_id(factory, "hyp8@example.com")

    async def fake(settings, messages, *, json_mode: bool = True):
        return json.dumps(
            {
                "facts": [
                    {
                        "category": "preference",
                        "key": "preference",
                        "value": "夜跑",
                        "polarity": "like",
                        "strength": 7,
                    }
                ],
                "close_states": [],
                "reply": "",
                "skip": False,
            },
            ensure_ascii=False,
        )

    monkeypatch.setattr(schedule_parser, "_default_chat", fake)
    monkeypatch.setattr(
        chat_orchestrator.settings,
        "llm_api_key",
        SecretStr("test-key"),
    )
    monkeypatch.setattr(chat_orchestrator, "get_session_factory", lambda: factory)

    asyncio.run(
        chat_orchestrator.extract_profile_background(user_id, "我最近特别喜欢夜跑", "听起来不错")
    )

    async def check() -> list[ProfileFact]:
        async with factory() as session:
            return list(
                await session.scalars(select(ProfileFact).where(ProfileFact.user_id == user_id))
            )

    facts = asyncio.run(check())
    assert any(
        fact.category == "preference" and fact.polarity == "like" and "夜跑" in str(fact.value)
        for fact in facts
    )
