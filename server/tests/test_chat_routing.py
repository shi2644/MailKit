"""聊天编排路由回归：画像误追问与日程意图误判。"""

from __future__ import annotations

import asyncio
import json
from datetime import UTC, datetime, timedelta

from shared.db.models import CalendarEvent, ChatSession, Mailbox
from sqlalchemy import select

from app.schemas.schedule import ParsedScheduleEvent, ScheduleParseResponse
from app.services import schedule_parser
from tests.helpers import auth_headers, register_user
from tests.test_emails import _bind


def _fake_llm(
    monkeypatch,
    *,
    route: dict | None = None,
    parsed: dict | None = None,
    profile: dict | None = None,
    chat: str = "听起来不错。",
) -> list[list[dict[str, str]]]:
    """按提示词角色返回不同 JSON，并记录调用。"""
    calls: list[list[dict[str, str]]] = []

    async def fake(settings, messages, *, json_mode: bool = True):
        calls.append(messages)
        system = messages[0]["content"]
        if "调度器" in system:
            return json.dumps(route or {"task": "chat", "confidence": 0.9}, ensure_ascii=False)
        if "画像抽取器" in system:
            return json.dumps(
                profile
                or {"facts": [], "close_states": [], "updates": {}, "reply": "", "skip": False},
                ensure_ascii=False,
            )
        if "意图解析器" in system:
            return json.dumps(parsed or {"intent": "unknown"}, ensure_ascii=False)
        return chat

    monkeypatch.setattr(schedule_parser, "_default_chat", fake)
    return calls


async def _seed_schedule(factory, address: str, title: str) -> str:
    """写入一条明天的日程，返回 ID。"""
    async with factory() as session:
        mailbox = await session.scalar(select(Mailbox).where(Mailbox.address == address))
        assert mailbox is not None
        start = datetime.now(UTC) + timedelta(days=1)
        event = CalendarEvent(
            user_id=mailbox.user_id,
            title=title,
            start_at=start,
            end_at=start + timedelta(minutes=30),
            all_day=False,
            source="manual",
        )
        session.add(event)
        await session.commit()
        return event.id


def test_profile_without_extraction_does_not_ask_onboarding_question(
    api_factory, monkeypatch
) -> None:
    """路由到 profile 但没有写入内容时按闲聊回复，不重复追问身份槽位。"""
    client, sender, _ = api_factory
    tokens = register_user((client, sender), "route1@example.com")
    headers = auth_headers(tokens)
    _fake_llm(
        monkeypatch,
        route={"task": "profile", "action": "update", "keyword": "", "confidence": 0.9},
        chat="听起来今天挺顺的。",
    )

    response = client.post(
        "/chat/command",
        json={"text": "今天状态不错"},
        headers=headers,
    )
    assert response.status_code == 200
    message = response.json()["message"]
    assert message == "听起来今天挺顺的。"
    assert "学生、在职" not in message


def test_schedule_query_ignores_time_word_keyword(api_factory, monkeypatch) -> None:
    """模型把“明天”当关键词返回时，不能拿去过滤日程标题。"""
    client, sender, factory = api_factory
    tokens = register_user((client, sender), "route2@example.com")
    headers = auth_headers(tokens)
    _bind(client, sender, headers, "route2-box@example.com")
    asyncio.run(_seed_schedule(factory, "route2-box@example.com", "组会"))
    _fake_llm(
        monkeypatch,
        route={
            "task": "calendar",
            "action": "query",
            "keyword": "明天",
            "confidence": 0.9,
        },
    )

    response = client.post(
        "/chat/command",
        json={"text": "明天有什么日程"},
        headers=headers,
    )
    assert response.status_code == 200
    body = response.json()
    assert body["affected"] == 1
    assert "组会" in body["message"]


def test_add_to_schedule_routes_to_create(api_factory, monkeypatch) -> None:
    """“把课加到日程”这类无固定词序的表达交给模型，创建成功。"""
    client, sender, factory = api_factory
    tokens = register_user((client, sender), "route3@example.com")
    headers = auth_headers(tokens)
    _bind(client, sender, headers, "route3-box@example.com")
    tomorrow = (datetime.now(UTC) + timedelta(days=1)).replace(
        hour=10, minute=0, second=0, microsecond=0
    )
    _fake_llm(
        monkeypatch,
        route={
            "task": "calendar",
            "action": "create",
            "keyword": "",
            "confidence": 0.9,
        },
        parsed={
            "intent": "create_schedule",
            "schedule_title": "上课",
            "schedule_start": tomorrow.isoformat(),
            "schedule_all_day": False,
        },
    )

    response = client.post(
        "/chat/command",
        json={"text": "把明天的课加到日程"},
        headers=headers,
    )
    assert response.status_code == 200
    body = response.json()
    assert body["affected"] == 1
    assert body["targets"][0]["title"] == "上课"


def test_calendar_create_rejects_non_schedule_parse(api_factory, monkeypatch) -> None:
    """日程创建路径只接受日程解析结果，避免误执行邮件动作。"""
    client, sender, _ = api_factory
    tokens = register_user((client, sender), "route4@example.com")
    headers = auth_headers(tokens)
    _fake_llm(
        monkeypatch,
        route={
            "task": "calendar",
            "action": "create",
            "keyword": "",
            "confidence": 0.9,
        },
        parsed={"intent": "archive_email", "keyword": "奖学金"},
    )

    response = client.post(
        "/chat/command",
        json={"text": "提醒我处理奖学金邮件"},
        headers=headers,
    )
    assert response.status_code == 200
    body = response.json()
    assert body["affected"] == 0
    assert "没能把这句解析成日程" in body["message"]


def test_delete_schedule_uses_router_keyword(api_factory, monkeypatch) -> None:
    """删除日程使用路由标题，不再二次调用意图解析。"""
    client, sender, factory = api_factory
    tokens = register_user((client, sender), "route5@example.com")
    headers = auth_headers(tokens)
    _bind(client, sender, headers, "route5-box@example.com")
    schedule_id = asyncio.run(_seed_schedule(factory, "route5-box@example.com", "项目周会"))
    calls = _fake_llm(
        monkeypatch,
        route={
            "task": "calendar",
            "action": "delete",
            "keyword": "项目周会",
            "confidence": 0.9,
        },
    )

    response = client.post(
        "/chat/command",
        json={"text": "删除日程项目周会"},
        headers=headers,
    )
    assert response.status_code == 200
    body = response.json()
    assert body["needs_confirmation"] is True
    assert body["targets"][0]["id"] == schedule_id
    assert not any("意图解析器" in messages[0]["content"] for messages in calls)


def test_schedule_query_is_not_subscription(api_factory) -> None:
    """“明天日程”应查询日程，而不是进入周期订阅草稿。"""
    client, sender, _ = api_factory
    tokens = register_user((client, sender), "route-query@example.com")
    headers = auth_headers(tokens)

    response = client.post(
        "/chat/command", json={"text": "明天日程"}, headers=headers
    )
    assert response.status_code == 200
    body = response.json()
    assert body["task"] == "calendar"
    assert body["intent"] == "calendar_query"


def test_draft_switch_clears_state(api_factory) -> None:
    """草稿中问能力/切话题时，先退出当前流程。"""
    client, sender, factory = api_factory
    tokens = register_user((client, sender), "route-draft@example.com")
    headers = auth_headers(tokens)
    user_id = tokens["user"]["id"]

    async def seed_state() -> str:
        async with factory() as session:
            chat_session = ChatSession(
                user_id=user_id,
                state={
                    "kind": "subscription_draft",
                    "title": "明天日程",
                    "rrule": "daily",
                },
            )
            session.add(chat_session)
            await session.commit()
            return chat_session.id

    session_id = asyncio.run(seed_state())
    response = client.post(
        "/chat/command", json={"text": "你能做什么"}, headers=headers
    )
    assert response.status_code == 200
    body = response.json()
    assert body["task"] == "chat"
    assert "制定长期规划" in body["message"]

    async def state_cleared() -> bool:
        async with factory() as session:
            saved = await session.get(ChatSession, session_id)
            assert saved is not None
            return saved.state is None

    assert asyncio.run(state_cleared()) is True


def test_draft_cancel_clears_state(api_factory) -> None:
    """草稿中明确取消时退出，不再追问。"""
    client, sender, factory = api_factory
    tokens = register_user((client, sender), "route-cancel@example.com")
    headers = auth_headers(tokens)
    user_id = tokens["user"]["id"]

    async def seed_state() -> str:
        async with factory() as session:
            chat_session = ChatSession(
                user_id=user_id,
                state={"kind": "calendar_draft", "title": "开会"},
            )
            session.add(chat_session)
            await session.commit()
            return chat_session.id

    session_id = asyncio.run(seed_state())
    response = client.post(
        "/chat/command",
        json={"text": "取消 我不想聊了"},
        headers=headers,
    )
    body = response.json()
    assert body["task"] == "chat"
    assert "先放下" in body["message"]

    async def state_cleared() -> bool:
        async with factory() as session:
            saved = await session.get(ChatSession, session_id)
            assert saved is not None
            return saved.state is None

    assert asyncio.run(state_cleared()) is True


def test_vague_morning_time_asks_for_clock(api_factory, monkeypatch) -> None:
    """只说“早上”时不能默认 8 点创建日程。"""
    client, sender, factory = api_factory
    tokens = register_user((client, sender), "route-vague@example.com")
    headers = auth_headers(tokens)
    _fake_llm(
        monkeypatch,
        route={
            "task": "calendar",
            "action": "create",
            "keyword": "",
            "confidence": 0.9,
        },
    )
    tomorrow = (datetime.now(UTC) + timedelta(days=1)).replace(
        hour=8, minute=0, second=0, microsecond=0
    )

    async def fake_parse(text: str, now=None):
        return ScheduleParseResponse(
            events=[
                ParsedScheduleEvent(
                    title="上计算机网络",
                    start=tomorrow.isoformat(),
                    end=None,
                    all_day=False,
                )
            ],
            reason=None,
        )

    monkeypatch.setattr(schedule_parser, "parse_schedule_text", fake_parse)
    response = client.post(
        "/chat/command",
        json={"text": "明天早上提醒我去上计算机网络"},
        headers=headers,
    )
    body = response.json()
    assert response.status_code == 200
    assert body["task"] == "calendar"
    assert body["affected"] == 0
    assert "想定在几点" in body["message"]


def test_capability_answer_mentions_long_term_plan(api_factory) -> None:
    """能力介绍包含长期规划，不再只推查邮件/日程。"""
    client, sender, _ = api_factory
    tokens = register_user((client, sender), "route-cap@example.com")
    headers = auth_headers(tokens)

    response = client.post(
        "/chat/command", json={"text": "你能做什么"}, headers=headers
    )
    body = response.json()
    assert response.status_code == 200
    assert body["task"] == "chat"
    assert "制定长期规划" in body["message"]
    assert "陪你聊天" in body["message"]


def test_delete_schedule_by_time(api_factory) -> None:
    """“删掉明天 10 点的日程”要按时间定位并二次确认。"""
    client, sender, factory = api_factory
    tokens = register_user((client, sender), "route-delete-time@example.com")
    headers = auth_headers(tokens)
    user_id = tokens["user"]["id"]

    async def seed() -> str:
        async with factory() as session:
            start = (datetime.now(UTC) + timedelta(hours=8) + timedelta(days=1)).replace(
                hour=2, minute=0, second=0, microsecond=0
            )
            event = CalendarEvent(
                user_id=user_id,
                title="上计算机网络",
                start_at=start,
                end_at=start + timedelta(minutes=30),
                all_day=False,
                source="manual",
            )
            session.add(event)
            await session.commit()
            return event.id

    event_id = asyncio.run(seed())
    response = client.post(
        "/chat/command",
        json={"text": "删掉明天 10点的日程"},
        headers=headers,
    )
    body = response.json()
    assert response.status_code == 200
    assert body["task"] == "calendar"
    assert body["needs_confirmation"] is True
    assert body["targets"][0]["id"] == event_id

    confirmed = client.post(
        "/chat/command",
        json={"text": "删掉明天 10点的日程", "confirm": True},
        headers=headers,
    ).json()
    assert confirmed["affected"] == 1

    async def gone() -> bool:
        async with factory() as session:
            return await session.get(CalendarEvent, event_id) is None

    assert asyncio.run(gone()) is True


def test_pasted_activity_routes_to_calendar_create() -> None:
    """长活动说明应直接进入日程解析，而不是当作修改日程。"""
    from app.services.chat_orchestrator import _looks_like_pasted_event

    text = (
        "“百万英才汇南粤”招聘会就在本周末。"
        "时间：12月12日—13日（本周六、日）。"
        "地点：深圳会展中心1、2号馆。现场有超2000家企业。"
    )
    assert _looks_like_pasted_event(text) is True


def test_product_idea_does_not_route_to_calendar(api_factory) -> None:
    """“我想给你加一个日程重排”是产品想法，不是查日程。"""
    client, sender, _ = api_factory
    tokens = register_user((client, sender), "route-idea@example.com")
    headers = auth_headers(tokens)

    body = client.post(
        "/chat/command",
        json={
            "text": "我有个新想法，我想给你加一个根据现有日程的优先级和紧急程度做重排"
        },
        headers=headers,
    ).json()
    assert body["task"] == "chat"
    assert "只读预览" in body["message"]


def test_music_song_request_asks_for_channel(api_factory) -> None:
    """“找几首放松音乐”不是找音乐活动，先说明能力边界。"""
    client, sender, _ = api_factory
    tokens = register_user((client, sender), "route-music@example.com")
    headers = auth_headers(tokens)

    body = client.post(
        "/chat/command",
        json={"text": "可以帮我找几首放松的音乐吗？"},
        headers=headers,
    ).json()
    assert body["task"] == "chat"
    assert "不能直接上网搜歌" in body["message"]
