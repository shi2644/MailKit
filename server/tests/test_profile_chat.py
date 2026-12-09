"""画像接口与聊天编排的集成测试。"""

from __future__ import annotations

import asyncio
import json
from datetime import UTC, datetime, timedelta

from shared.db.models import Email, EmailAssessment, Mailbox, ProfileChange, ProfileFact
from sqlalchemy import select

from app.services import schedule_parser
from tests.helpers import auth_headers, register_user
from tests.test_emails import _bind, _seed


def _fake_profile_extract(monkeypatch, updates: dict, reply: str = "记下了") -> None:
    """让画像抽取返回固定 updates。"""

    async def fake(settings, messages):
        return json.dumps(
            {"updates": updates, "reply": reply, "skip": False},
            ensure_ascii=False,
        )

    monkeypatch.setattr(schedule_parser, "_default_chat", fake)


def _fake_profile_facts(
    monkeypatch,
    facts: list[dict],
    close_states: list[str] | None = None,
    reply: str = "记下了",
) -> None:
    """让画像抽取返回事实流。"""

    async def fake(settings, messages):
        return json.dumps(
            {
                "facts": facts,
                "close_states": close_states or [],
                "reply": reply,
                "skip": False,
            },
            ensure_ascii=False,
        )

    monkeypatch.setattr(schedule_parser, "_default_chat", fake)


def test_profile_requires_login(api) -> None:
    client, _ = api
    assert client.get("/profile").status_code == 401
    assert client.patch("/profile", json={}).status_code == 401


def test_profile_created_lazily(api_factory) -> None:
    """首次读取画像时创建空画像，并给出第一个问题。"""
    client, sender, _ = api_factory
    tokens = register_user((client, sender), "profile1@example.com")
    headers = auth_headers(tokens)

    response = client.get("/profile", headers=headers)
    assert response.status_code == 200
    body = response.json()
    assert body["completion"] == 0
    assert body["next_slot"] == "identity_type"
    assert body["status"] == "empty"


def test_profile_patch_records_version(api_factory) -> None:
    """手动更新画像：版本递增、diff 落库、槽位推进。"""
    client, sender, factory = api_factory
    tokens = register_user((client, sender), "profile2@example.com")
    headers = auth_headers(tokens)

    response = client.patch(
        "/profile",
        json={
            "identity_type": "student",
            "stage": "undergrad",
            "major": "计算机科学与技术",
            "personality": ["理性", "好奇", "慢热"],
            "mbti": "intj",
            "wants": ["去冰岛看极光", "学潜水"],
            "interests": ["摄影", "骑行"],
            "topics": [{"code": "career", "weight": 8}],
        },
        headers=headers,
    )
    assert response.status_code == 200
    body = response.json()
    assert body["version"] == 2
    assert body["next_slot"] == "research_directions"
    assert body["personality"] == ["理性", "好奇", "慢热"]
    assert body["mbti"] == "INTJ"
    assert body["wants"] == ["去冰岛看极光", "学潜水"]
    assert body["topics"][0]["code"] == "career"
    assert body["completion"] > 0

    async def check() -> None:
        async with factory() as session:
            changes = list(await session.scalars(select(ProfileChange)))
            assert len(changes) == 1
            assert changes[0].version_from == 1
            assert changes[0].version_to == 2
            assert "identity_type" in (changes[0].diff or {})

    asyncio.run(check())


def test_chat_profile_collects_slots(api_factory, monkeypatch) -> None:
    """聊天回答写入画像，并继续追问下一个槽位。"""
    client, sender, factory = api_factory
    tokens = register_user((client, sender), "profile3@example.com")
    headers = auth_headers(tokens)
    _fake_profile_extract(
        monkeypatch,
        {"identity_type": "student", "stage": "undergrad", "major": "计算机"},
    )

    response = client.post(
        "/chat/command",
        json={"text": "我是计算机专业大三学生"},
        headers=headers,
    )
    assert response.status_code == 200
    body = response.json()
    assert body["task"] == "profile"
    assert "重点关注哪些方向" in body["message"]

    async def check() -> None:
        async with factory() as session:
            from shared.db.models import UserProfile

            profile = await session.scalar(select(UserProfile))
            assert profile is not None
            assert profile.identity_type == "student"
            assert profile.stage == "undergrad"
            assert profile.major == "计算机"

    asyncio.run(check())


def test_chat_profile_stage_fallback_when_model_omits(monkeypatch) -> None:
    """模型理解“硕士”但漏填 stage 时，规则兜底仍要写入。"""
    from app.services.chat_orchestrator import _extract_profile_updates

    _fake_profile_extract(
        monkeypatch,
        {"identity_type": "student"},
        reply="硕士阶段呀",
    )

    updates, _facts, _close, _reply, _skip = asyncio.run(
        _extract_profile_updates("硕士", "stage", {})
    )
    assert updates["stage"] == "master"


def test_chat_profile_major_from_self_intro(api_factory, monkeypatch) -> None:
    """“我是计算机专业”要落成 major，而不是只留 role。"""
    client, sender, _ = api_factory
    tokens = register_user((client, sender), "profile-major@example.com")
    headers = auth_headers(tokens)
    _fake_profile_extract(
        monkeypatch,
        {"identity_type": "student"},
        reply="计算机专业呀",
    )

    response = client.post(
        "/chat/command",
        json={"text": "我是计算机专业"},
        headers=headers,
    )
    assert response.status_code == 200
    profile = client.get("/profile", headers=headers).json()
    assert profile["major"] == "计算机"


def test_chat_profile_collects_rich_dimensions(api_factory, monkeypatch) -> None:
    """聊天可写入性格、MBTI、最近在忙与想做的事。"""
    client, sender, _ = api_factory
    tokens = register_user((client, sender), "profile-rich@example.com")
    headers = auth_headers(tokens)
    _fake_profile_extract(
        monkeypatch,
        {
            "identity_type": "employed",
            "personality": ["外向", "好奇", "行动派"],
            "mbti": "enfp",
            "work_content": "在做一个新产品",
            "wants": ["去冰岛", "学潜水"],
        },
    )

    response = client.post(
        "/chat/command",
        json={
            "text": "我是产品经理，性格外向好奇，MBTI 是 ENFP，最近在忙新产品，想去冰岛和学潜水"
        },
        headers=headers,
    )
    assert response.status_code == 200
    assert response.json()["task"] == "profile"

    profile = client.get("/profile", headers=headers).json()
    assert profile["personality"] == ["外向", "好奇", "行动派"]
    assert profile["mbti"] == "ENFP"
    assert profile["work_content"] == "在做一个新产品"
    assert profile["wants"] == ["去冰岛", "学潜水"]


def test_chat_profile_view_does_not_ask(api_factory) -> None:
    """查看画像直接展示摘要，不触发抽取。"""
    client, sender, _ = api_factory
    tokens = register_user((client, sender), "profile4@example.com")
    headers = auth_headers(tokens)
    client.patch(
        "/profile",
        json={"identity_type": "student", "major": "信息管理"},
        headers=headers,
    )

    response = client.post(
        "/chat/command", json={"text": "看看我的画像"}, headers=headers
    )
    assert response.status_code == 200
    body = response.json()
    assert body["task"] == "profile"
    assert "信息管理" in body["message"]
    assert "👤" in body["message"]
    assert "\n" in body["message"]


def test_chat_email_query(api_factory) -> None:
    """查询邮件只返回元数据，不调用模型。"""
    client, sender, factory = api_factory
    tokens = register_user((client, sender), "profile5@example.com")
    headers = auth_headers(tokens)
    _bind(client, sender, headers, "profile5-box@example.com")
    asyncio.run(_seed(factory, "profile5-box@example.com"))

    response = client.post(
        "/chat/command", json={"text": "找一下最新邮件"}, headers=headers
    )
    assert response.status_code == 200
    body = response.json()
    assert body["task"] == "email"
    assert body["affected"] == 1
    assert "最新邮件" in body["message"]


def test_chat_recommend_uses_profile(api_factory) -> None:
    """推荐只从近期邮件候选中按画像主题打分。"""
    client, sender, factory = api_factory
    tokens = register_user((client, sender), "profile6@example.com")
    headers = auth_headers(tokens)
    _bind(client, sender, headers, "profile6-box@example.com")
    email_id = asyncio.run(_seed(factory, "profile6-box@example.com"))

    async def seed_assessment() -> None:
        async with factory() as session:
            session.add(
                EmailAssessment(
                    email_id=email_id,
                    importance="normal",
                    score=60,
                    confidence=0.9,
                    decision="digest",
                    urgency="later",
                    urgency_score=0.0,
                    topics=["campus"],
                    assessed_at=datetime(2026, 12, 1, tzinfo=UTC),
                )
            )
            await session.commit()

    asyncio.run(seed_assessment())
    client.patch(
        "/profile",
        json={"identity_type": "student", "topics": [{"code": "campus", "weight": 8}]},
        headers=headers,
    )

    response = client.post(
        "/chat/command", json={"text": "推荐点活动"}, headers=headers
    )
    assert response.status_code == 200
    body = response.json()
    assert body["task"] == "recommend"
    assert body["affected"] == 1
    assert "最新邮件" in body["message"]


def test_profile_facts_api_keeps_likes_and_dislikes(api_factory) -> None:
    """事实接口同时记录喜欢与不喜欢，并在改口时保留旧记录。"""
    client, sender, factory = api_factory
    tokens = register_user((client, sender), "facts1@example.com")
    headers = auth_headers(tokens)

    response = client.post(
        "/profile/facts",
        json={
            "facts": [
                {"category": "identity", "key": "role", "value": "job_seeker"},
                {
                    "category": "preference",
                    "key": "preference",
                    "value": "咖啡",
                    "polarity": "like",
                    "strength": 7,
                },
                {
                    "category": "preference",
                    "key": "preference",
                    "value": "早起",
                    "polarity": "dislike",
                    "strength": 9,
                },
                {
                    "category": "state",
                    "key": "life_state",
                    "value": {"label": "备考", "intensity": 8},
                },
                {"category": "goal", "key": "goal", "value": "找产品工作"},
            ]
        },
        headers=headers,
    )
    assert response.status_code == 200
    body = response.json()
    assert body["roles"] == ["job_seeker"]
    assert [item["value"] for item in body["likes"]] == ["咖啡"]
    assert [item["value"] for item in body["dislikes"]] == ["早起"]
    assert body["current_states"][0]["value"]["label"] == "备考"
    assert body["goals"][0]["value"] == "找产品工作"
    assert body["version"] == 2

    changed = client.post(
        "/profile/facts",
        json={
            "facts": [
                {
                    "category": "preference",
                    "key": "preference",
                    "value": "咖啡",
                    "polarity": "dislike",
                    "strength": 8,
                }
            ]
        },
        headers=headers,
    )
    assert changed.status_code == 200
    changed_body = changed.json()
    assert all(item["value"] != "咖啡" for item in changed_body["likes"])
    assert any(item["value"] == "咖啡" for item in changed_body["dislikes"])

    async def check_history() -> None:
        async with factory() as session:
            rows = list(await session.scalars(select(ProfileFact)))
            coffee = [row for row in rows if row.value == "咖啡"]
            assert len(coffee) == 2
            assert {row.status for row in coffee} == {"active", "superseded"}

    asyncio.run(check_history())


def test_chat_collects_likes_dislikes_and_state(api_factory, monkeypatch) -> None:
    """聊天一句话可以写入喜欢、不喜欢和当前状态。"""
    client, sender, _ = api_factory
    tokens = register_user((client, sender), "facts2@example.com")
    headers = auth_headers(tokens)
    _fake_profile_facts(
        monkeypatch,
        [
            {
                "category": "preference",
                "key": "preference",
                "value": "咖啡",
                "polarity": "like",
                "strength": 7,
            },
            {
                "category": "preference",
                "key": "preference",
                "value": "早起",
                "polarity": "dislike",
                "strength": 9,
            },
            {
                "category": "state",
                "key": "life_state",
                "value": {"label": "备考", "intensity": 8},
            },
        ],
    )

    response = client.post(
        "/chat/command",
        json={"text": "我喜欢咖啡，不喜欢早起，最近在备考"},
        headers=headers,
    )
    assert response.status_code == 200
    assert response.json()["task"] == "profile"

    profile = client.get("/profile", headers=headers).json()
    assert [item["value"] for item in profile["likes"]] == ["咖啡"]
    assert [item["value"] for item in profile["dislikes"]] == ["早起"]
    assert profile["current_states"][0]["value"]["label"] == "备考"


def test_chat_closes_finished_state(api_factory, monkeypatch) -> None:
    """“考完了”结束状态，而不是删除历史。"""
    client, sender, factory = api_factory
    tokens = register_user((client, sender), "facts3@example.com")
    headers = auth_headers(tokens)
    client.post(
        "/profile/facts",
        json={
            "facts": [
                {
                    "category": "state",
                    "key": "life_state",
                    "value": {"label": "备考"},
                }
            ]
        },
        headers=headers,
    )
    _fake_profile_facts(monkeypatch, [], close_states=["备考"])

    response = client.post(
        "/chat/command", json={"text": "考完了"}, headers=headers
    )
    assert response.status_code == 200
    assert response.json()["task"] == "profile"
    profile = client.get("/profile", headers=headers).json()
    assert profile["current_states"] == []

    async def check_ended() -> None:
        async with factory() as session:
            rows = list(await session.scalars(select(ProfileFact)))
            assert rows[0].status == "ended"
            assert rows[0].valid_to is not None

    asyncio.run(check_ended())


def test_recommend_respects_dislike(api_factory) -> None:
    """明确不喜欢的词命中候选时，不推荐该邮件。"""
    client, sender, factory = api_factory
    tokens = register_user((client, sender), "facts4@example.com")
    headers = auth_headers(tokens)
    _bind(client, sender, headers, "facts4-box@example.com")
    email_id = asyncio.run(_seed(factory, "facts4-box@example.com"))

    async def rename() -> None:
        async with factory() as session:
            email = await session.get(Email, email_id)
            assert email is not None
            email.subject = "早起打卡活动"
            await session.commit()

    asyncio.run(rename())
    client.post(
        "/profile/facts",
        json={
            "facts": [
                {
                    "category": "preference",
                    "key": "preference",
                    "value": "早起",
                    "polarity": "dislike",
                    "strength": 9,
                },
                {
                    "category": "preference",
                    "key": "preference",
                    "value": "咖啡",
                    "polarity": "like",
                    "strength": 7,
                },
            ]
        },
        headers=headers,
    )

    response = client.post(
        "/chat/command", json={"text": "推荐点活动"}, headers=headers
    )
    assert response.status_code == 200
    body = response.json()
    assert body["task"] == "recommend"
    assert body["affected"] == 0
    assert "没有找到" in body["message"]


def test_chat_applies_facts_and_updates_together(api_factory, monkeypatch) -> None:
    """事实与固定槽位同时返回时都要落库，不能二选一丢掉。"""
    client, sender, _ = api_factory
    tokens = register_user((client, sender), "profile-both@example.com")
    headers = auth_headers(tokens)

    async def fake(settings, messages):
        return json.dumps(
            {
                "facts": [
                    {"category": "identity", "key": "role", "value": "硕士生"},
                    {
                        "category": "identity",
                        "key": "major",
                        "value": "人工智能",
                    },
                ],
                "updates": {
                    "stage": "master",
                    "mbti": "entj",
                    "personality": ["理性", "好奇"],
                },
                "reply": "记下了",
                "skip": False,
            },
            ensure_ascii=False,
        )

    monkeypatch.setattr(schedule_parser, "_default_chat", fake)
    response = client.post(
        "/chat/command",
        json={"text": "我是人工智能专业硕士，ENTJ，理性好奇"},
        headers=headers,
    )
    assert response.status_code == 200
    assert response.json()["task"] == "profile"

    profile = client.get("/profile", headers=headers).json()
    assert profile["identity_type"] == "student"
    assert profile["stage"] == "master"
    assert profile["major"] == "人工智能"
    assert profile["mbti"] == "ENTJ"
    assert profile["personality"] == ["理性", "好奇"]
    assert profile["next_slot"] not in {"identity_type", "stage", "major", "mbti"}


def test_profile_canonicalizes_duplicate_roles(api_factory) -> None:
    """“学生 / student / 计算机专业学生 / 硕士生”只保留一条 active 角色。"""
    client, sender, factory = api_factory
    tokens = register_user((client, sender), "profile-role-dedup@example.com")
    headers = auth_headers(tokens)

    response = client.post(
        "/profile/facts",
        json={
            "facts": [
                {"category": "identity", "key": "role", "value": value}
                for value in ("学生", "student", "计算机专业学生", "硕士生")
            ]
        },
        headers=headers,
    )
    assert response.status_code == 200
    body = response.json()
    assert body["identity_type"] == "student"
    assert body["roles"] == ["student"]
    assert body["stage"] == "master"
    assert body["next_slot"] not in {"identity_type", "stage"}

    async def active_roles() -> list[ProfileFact]:
        async with factory() as session:
            return list(
                await session.scalars(
                    select(ProfileFact).where(
                        ProfileFact.category == "identity",
                        ProfileFact.key == "role",
                        ProfileFact.status == "active",
                    )
                )
            )

    rows = asyncio.run(active_roles())
    assert len(rows) == 1
    assert rows[0].value == "student"


def test_profile_ignores_pronoun_preference(api_factory) -> None:
    """“这些计划”是对话指代，不能存成稳定偏好。"""
    client, sender, _ = api_factory
    tokens = register_user((client, sender), "profile-noise@example.com")
    headers = auth_headers(tokens)

    response = client.post(
        "/profile/facts",
        json={
            "facts": [
                {
                    "category": "preference",
                    "key": "preference",
                    "value": "这些计划",
                    "polarity": "dislike",
                }
            ]
        },
        headers=headers,
    )
    assert response.status_code == 200
    assert response.json()["dislikes"] == []


def test_profile_background_extract_does_not_use_weak_fallback(monkeypatch) -> None:
    """后台闲聊抽取失败时不写关键词弱信号。"""
    from app.services import chat_orchestrator

    async def fail(settings, messages):
        raise RuntimeError("model down")

    monkeypatch.setattr(schedule_parser, "_default_chat", fail)
    updates, facts, close_states, reply, skip = asyncio.run(
        chat_orchestrator._extract_profile_updates(
            "我喜欢咖啡", None, {}, allow_fallback=False
        )
    )
    assert updates == {}
    assert facts == []
    assert close_states == []
    assert reply == ""
    assert skip is False


def test_profile_delete_named_items_from_chat(api_factory) -> None:
    """画像摘要后说“这几个删掉”要移除画像项，不能去删日程。"""
    client, sender, _ = api_factory
    tokens = register_user((client, sender), "profile-del@example.com")
    headers = auth_headers(tokens)
    client.post(
        "/profile/facts",
        json={
            "facts": [
                {
                    "category": "preference",
                    "key": "preference",
                    "value": "音乐",
                    "polarity": "like",
                    "strength": 7,
                },
                {
                    "category": "preference",
                    "key": "preference",
                    "value": "rap",
                    "polarity": "like",
                    "strength": 6,
                },
                {
                    "category": "preference",
                    "key": "preference",
                    "value": "创业",
                    "polarity": "like",
                    "strength": 9,
                },
            ]
        },
        headers=headers,
    )
    client.post("/chat/command", json={"text": "我的画像"}, headers=headers)

    body = client.post(
        "/chat/command",
        json={"text": "音乐、rap 这几个删掉"},
        headers=headers,
    ).json()
    assert body["task"] == "profile"
    assert "已从画像里移除" in body["message"]

    profile = client.get("/profile", headers=headers).json()
    likes = [item["value"] for item in profile["likes"]]
    assert "音乐" not in likes
    assert "rap" not in likes
    assert "创业" in likes


def test_preference_conflict_closes_synonym_like(api_factory) -> None:
    """“不喜欢唱歌跳舞”要关掉已有的“唱跳”喜欢，避免画像自相矛盾。"""
    client, sender, _ = api_factory
    tokens = register_user((client, sender), "profile-conflict@example.com")
    headers = auth_headers(tokens)
    client.post(
        "/profile/facts",
        json={
            "facts": [
                {
                    "category": "preference",
                    "key": "preference",
                    "value": "唱跳",
                    "polarity": "like",
                    "strength": 7,
                }
            ]
        },
        headers=headers,
    )
    client.post(
        "/profile/facts",
        json={
            "facts": [
                {
                    "category": "preference",
                    "key": "preference",
                    "value": "唱歌跳舞",
                    "polarity": "dislike",
                    "strength": 6,
                }
            ]
        },
        headers=headers,
    )

    profile = client.get("/profile", headers=headers).json()
    likes = [item["value"] for item in profile["likes"]]
    dislikes = [item["value"] for item in profile["dislikes"]]
    assert "唱跳" not in likes
    assert "唱歌跳舞" in dislikes


def test_existing_preference_conflict_is_reconciled_on_read(
    api_factory,
) -> None:
    """历史数据里的“唱跳喜欢 + 唱歌跳舞不喜欢”读取时要收敛。"""
    client, sender, factory = api_factory
    tokens = register_user((client, sender), "profile-reconcile@example.com")
    headers = auth_headers(tokens)
    _bind(client, sender, headers, "profile-reconcile-box@example.com")

    async def seed() -> None:
        async with factory() as session:
            mailbox = await session.scalar(
                select(Mailbox).where(
                    Mailbox.address == "profile-reconcile-box@example.com"
                )
            )
            assert mailbox is not None
            now = datetime.now(UTC)
            session.add_all(
                [
                    ProfileFact(
                        user_id=mailbox.user_id,
                        category="preference",
                        key="preference",
                        value="唱跳",
                        polarity="like",
                        strength=7,
                        status="active",
                        created_at=now - timedelta(hours=1),
                        updated_at=now - timedelta(hours=1),
                    ),
                    ProfileFact(
                        user_id=mailbox.user_id,
                        category="preference",
                        key="preference",
                        value="唱歌跳舞",
                        polarity="dislike",
                        strength=6,
                        status="active",
                        created_at=now,
                        updated_at=now,
                    ),
                ]
            )
            await session.commit()

    asyncio.run(seed())
    profile = client.get("/profile", headers=headers).json()
    likes = [item["value"] for item in profile["likes"]]
    dislikes = [item["value"] for item in profile["dislikes"]]
    assert "唱跳" not in likes
    assert "唱歌跳舞" in dislikes


def test_profile_detail_after_summary_uses_profile_view(api_factory) -> None:
    """画像摘要后说“详情”应回到画像，而不是闲聊。"""
    client, sender, _ = api_factory
    tokens = register_user((client, sender), "profile-detail-follow@example.com")
    headers = auth_headers(tokens)
    client.patch(
        "/profile",
        json={"identity_type": "student", "major": "计算机"},
        headers=headers,
    )
    first = client.post(
        "/chat/command", json={"text": "我的画像"}, headers=headers
    ).json()
    body = client.post(
        "/chat/command",
        json={"text": "详情", "session_id": first["session_id"]},
        headers=headers,
    ).json()
    assert body["task"] == "profile"
    assert "计算机" in body["message"]
