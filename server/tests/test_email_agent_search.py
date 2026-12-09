"""Agent 邮件搜索筛选与推荐排序测试。"""

from __future__ import annotations

import asyncio
from datetime import UTC, datetime, timedelta

from shared.db.models import Email, EmailAssessment, Mailbox
from sqlalchemy import select

from app.services.email_search import context_keywords
from tests.helpers import auth_headers, register_user
from tests.test_emails import _bind


def _seed_search_emails(factory, address: str) -> tuple[str, str, str]:
    """写入三封不同时间/附件/未读/研判的邮件。"""

    async def seed() -> tuple[str, str, str]:
        async with factory() as session:
            mailbox = await session.scalar(
                select(Mailbox).where(Mailbox.address == address)
            )
            assert mailbox is not None
            now = datetime.now(UTC)
            urgent = Email(
                mailbox_id=mailbox.id,
                provider_message_id="<urgent@example.com>",
                subject="奖学金通知",
                sender_name="教务处",
                sender_address="jwc@example.com",
                snippet="奖学金申请即将截止",
                received_at=now - timedelta(days=1),
                has_attachments=True,
                is_read_in_provider=False,
            )
            normal = Email(
                mailbox_id=mailbox.id,
                provider_message_id="<normal@example.com>",
                subject="社团活动",
                sender_name="社团",
                sender_address="club@example.com",
                snippet="周末社团活动",
                received_at=now - timedelta(days=10),
                is_read_in_provider=True,
            )
            old = Email(
                mailbox_id=mailbox.id,
                provider_message_id="<old@example.com>",
                subject="旧邮件",
                sender_name="老师",
                sender_address="teacher@example.com",
                snippet="很久以前的邮件",
                received_at=now - timedelta(days=40),
                is_read_in_provider=False,
            )
            session.add_all([urgent, normal, old])
            await session.flush()
            session.add_all(
                [
                    EmailAssessment(
                        email_id=urgent.id,
                        importance="important",
                        score=92,
                        confidence=0.95,
                        decision="push",
                        urgency="today",
                        urgency_score=0.9,
                        topics=["campus"],
                        summary="奖学金申请今天截止",
                    ),
                    EmailAssessment(
                        email_id=normal.id,
                        importance="normal",
                        score=60,
                        confidence=0.9,
                        decision="digest",
                        urgency="later",
                        urgency_score=0.0,
                        topics=["campus"],
                        summary="周末社团活动",
                    ),
                    EmailAssessment(
                        email_id=old.id,
                        importance="low",
                        score=10,
                        confidence=0.8,
                        decision="archive",
                        urgency="later",
                        urgency_score=0.0,
                        topics=[],
                        summary="旧邮件",
                    ),
                ]
            )
            await session.commit()
            return urgent.id, normal.id, old.id

    return asyncio.run(seed())


def test_search_recent_unread_with_attachment(api_factory) -> None:
    """时间 + 未读 + 附件组合筛选。"""
    client, sender, factory = api_factory
    tokens = register_user((client, sender), "search1@example.com")
    headers = auth_headers(tokens)
    _bind(client, sender, headers, "search1-box@example.com")
    urgent_id, _, _ = _seed_search_emails(factory, "search1-box@example.com")

    response = client.post(
        "/chat/command",
        json={"text": "找一下最近3天带附件的未读邮件"},
        headers=headers,
    )
    assert response.status_code == 200
    body = response.json()
    assert body["affected"] == 1
    assert body["targets"][0]["id"] == urgent_id
    assert "奖学金通知" in body["message"]
    assert "摘要" in body["message"]


def test_search_by_sender(api_factory) -> None:
    """按发件人筛选。"""
    client, sender, factory = api_factory
    tokens = register_user((client, sender), "search2@example.com")
    headers = auth_headers(tokens)
    _bind(client, sender, headers, "search2-box@example.com")
    _, normal_id, _ = _seed_search_emails(factory, "search2-box@example.com")

    response = client.post(
        "/chat/command",
        json={"text": "找一下社团发的邮件"},
        headers=headers,
    )
    body = response.json()
    assert body["affected"] == 1
    assert body["targets"][0]["id"] == normal_id
    assert "社团活动" in body["message"]


def test_search_important_and_urgent(api_factory) -> None:
    """重要/紧急筛选走 AI 研判字段。"""
    client, sender, factory = api_factory
    tokens = register_user((client, sender), "search3@example.com")
    headers = auth_headers(tokens)
    _bind(client, sender, headers, "search3-box@example.com")
    urgent_id, _, _ = _seed_search_emails(factory, "search3-box@example.com")

    important = client.post(
        "/chat/command",
        json={"text": "找一下重要的邮件"},
        headers=headers,
    ).json()
    assert important["affected"] == 1
    assert important["targets"][0]["id"] == urgent_id

    urgent = client.post(
        "/chat/command",
        json={"text": "找一下紧急邮件"},
        headers=headers,
    ).json()
    assert urgent["affected"] == 1
    assert urgent["targets"][0]["id"] == urgent_id


def test_recommend_ranks_urgent_profile_match_first(api_factory) -> None:
    """推荐把画像匹配 + 紧急未读排在普通活动前，并给出理由。"""
    client, sender, factory = api_factory
    tokens = register_user((client, sender), "search4@example.com")
    headers = auth_headers(tokens)
    _bind(client, sender, headers, "search4-box@example.com")
    urgent_id, _, _ = _seed_search_emails(factory, "search4-box@example.com")
    client.patch(
        "/profile",
        json={
            "identity_type": "student",
            "topics": [{"code": "campus", "weight": 8}],
        },
        headers=headers,
    )

    response = client.post(
        "/chat/command",
        json={"text": "推荐点活动"},
        headers=headers,
    )
    body = response.json()
    assert body["task"] == "recommend"
    assert body["affected"] >= 1
    assert body["targets"][0]["id"] == urgent_id
    assert "理由：" in body["message"]
    assert "紧急" in body["message"] or "今天截止" in body["message"]


def test_search_lost_found_synonym(api_factory) -> None:
    """“失物招领”能匹配到“失物认领”的邮件，不依赖模型扩展。"""
    client, sender, factory = api_factory
    tokens = register_user((client, sender), "search-lost@example.com")
    headers = auth_headers(tokens)
    _bind(client, sender, headers, "search-lost-box@example.com")

    async def seed() -> None:
        async with factory() as session:
            mailbox = await session.scalar(
                select(Mailbox).where(Mailbox.address == "search-lost-box@example.com")
            )
            assert mailbox is not None
            session.add(
                Email(
                    mailbox_id=mailbox.id,
                    provider_message_id="<lost@example.com>",
                    subject="失物认领通知 | Lost and Found Claim Notice",
                    sender_name="行政事务处",
                    sender_address="aso@example.com",
                    snippet="请前往学生活动中心认领遗失物品",
                    received_at=datetime.now(UTC),
                )
            )
            await session.commit()

    asyncio.run(seed())
    response = client.post(
        "/chat/command",
        json={"text": "有失物招领的邮件吗"},
        headers=headers,
    )
    body = response.json()
    assert response.status_code == 200
    assert body["affected"] == 1
    assert "失物认领" in body["message"]


def test_context_keywords_infer_lost_found() -> None:
    """“充电线丢了 → 查查邮件”能从上下文推出失物检索词。"""
    terms = context_keywords(
        "我最近有东西丢了\n充电线 你能帮我想想办法吗"
    )
    assert "失物" in terms
    assert "失物认领" in terms


def test_search_time_range_ignores_time_of_day_keyword(api_factory) -> None:
    """“昨天全天”只按时间筛选，不把“全天/下午”当关键词。"""
    client, sender, factory = api_factory
    tokens = register_user((client, sender), "search-time@example.com")
    headers = auth_headers(tokens)
    _bind(client, sender, headers, "search-time-box@example.com")
    urgent_id, _, _ = _seed_search_emails(factory, "search-time-box@example.com")

    response = client.post(
        "/chat/command",
        json={"text": "昨天全天的邮件"},
        headers=headers,
    )
    body = response.json()
    assert response.status_code == 200
    assert body["affected"] == 1
    assert body["targets"][0]["id"] == urgent_id

def test_inbox_recommendation_excludes_critical(api_factory) -> None:
    """重要/紧急邮件不进入收件箱 AI 推荐，普通匹配邮件才显示推荐。"""
    client, sender, factory = api_factory
    tokens = register_user((client, sender), "search5@example.com")
    headers = auth_headers(tokens)
    _bind(client, sender, headers, "search5-box@example.com")
    urgent_id, normal_id, _ = _seed_search_emails(factory, "search5-box@example.com")
    client.patch(
        "/profile",
        json={
            "identity_type": "student",
            "topics": [{"code": "campus", "weight": 8}],
        },
        headers=headers,
    )

    items = client.get("/emails", headers=headers).json()["items"]
    by_id = {item["id"]: item for item in items}
    assert by_id[urgent_id]["ai_recommended"] is False
    assert by_id[normal_id]["ai_recommended"] is True


def test_recommend_limit_parsing() -> None:
    """助手推荐条数按用户要求解析，未指定时默认 3 条。"""
    from app.services.chat_orchestrator import _recommend_limit

    assert _recommend_limit("推荐点活动") == 3
    assert _recommend_limit("推荐5个活动") == 5
    assert _recommend_limit("给我两条") == 2
    assert _recommend_limit("列 10 个") == 10
    assert _recommend_limit("全部推荐") == 10


def test_canonical_topics_match_ai_semantics() -> None:
    """自由标签能归一到画像主题，支持语义匹配。"""
    from app.services.email_recommend import canonical_topics

    topics = canonical_topics("强化学习与多模态学习", ("讲座", "具身智能"))
    assert {"ai", "academic"}.issubset(topics)


def test_pending_strictly_keeps_important_urgent_or_recommended(api_factory) -> None:
    """待处理只保留重要、紧急或 AI 推荐，其余自动归档并带理由。"""
    client, sender, factory = api_factory
    tokens = register_user((client, sender), "search6@example.com")
    headers = auth_headers(tokens)
    _bind(client, sender, headers, "search6-box@example.com")
    urgent_id, normal_id, old_id = _seed_search_emails(
        factory, "search6-box@example.com"
    )
    client.patch(
        "/profile",
        json={
            "identity_type": "student",
            "topics": [{"code": "campus", "weight": 8}],
        },
        headers=headers,
    )

    items = client.get("/emails", headers=headers).json()["items"]
    by_id = {item["id"]: item for item in items}
    assert by_id[urgent_id]["status"] in {"pending", "received"}
    assert by_id[normal_id]["status"] in {"pending", "received"}
    assert by_id[normal_id]["ai_recommended"] is True
    assert by_id[normal_id]["ai_recommend_reason"]
    assert by_id[old_id]["status"] == "archived"
    assert by_id[old_id]["archive_reason_text"]

    detail = client.get(f"/emails/{normal_id}", headers=headers).json()
    assert detail["ai_recommend_reason"]
    archived_detail = client.get(f"/emails/{old_id}", headers=headers).json()
    assert archived_detail["archive_reason_text"]


def test_pending_email_query_lists_pending(api_factory) -> None:
    """“待处理邮件”直接按状态筛选，不再当关键词搜索。"""
    client, sender, factory = api_factory
    tokens = register_user((client, sender), "search7@example.com")
    headers = auth_headers(tokens)
    _bind(client, sender, headers, "search7-box@example.com")
    _seed_search_emails(factory, "search7-box@example.com")

    body = client.post(
        "/chat/command", json={"text": "待处理邮件"}, headers=headers
    ).json()
    assert body["task"] == "email"
    assert body["affected"] >= 1
    assert "待处理" in body["message"]


def test_recommend_can_search_archived_with_structure(api_factory) -> None:
    """推荐可搜索已归档邮件，并带表情和清晰结构。"""
    client, sender, factory = api_factory
    tokens = register_user((client, sender), "search8@example.com")
    headers = auth_headers(tokens)
    _bind(client, sender, headers, "search8-box@example.com")

    async def seed() -> str:
        async with factory() as session:
            mailbox = await session.scalar(
                select(Mailbox).where(Mailbox.address == "search8-box@example.com")
            )
            assert mailbox is not None
            now = datetime.now(UTC)
            email = Email(
                mailbox_id=mailbox.id,
                provider_message_id="<startup@example.com>",
                subject="校园创业分享会",
                sender_name="创业中心",
                sender_address="startup@example.com",
                snippet="创业经验分享与项目招募",
                received_at=now - timedelta(days=2),
                status="archived",
                archived_at=now - timedelta(days=1),
                analysis_json={
                    "guess": {
                        "times": [
                            {
                                "type": "event",
                                "start_date": (now + timedelta(days=3)).strftime(
                                    "%Y-%m-%d"
                                ),
                                "start_time": "19:00",
                                "confidence": 0.9,
                            }
                        ]
                    }
                },
            )
            session.add(email)
            await session.flush()
            session.add(
                EmailAssessment(
                    email_id=email.id,
                    importance="normal",
                    score=50,
                    confidence=0.9,
                    decision="digest",
                    urgency="later",
                    urgency_score=0.0,
                    topics=["创业"],
                    summary="校园创业分享会",
                )
            )
            await session.commit()
            return email.id

    email_id = asyncio.run(seed())
    body = client.post(
        "/chat/command", json={"text": "推荐一些创业相关的"}, headers=headers
    ).json()
    assert body["task"] == "recommend"
    assert email_id in [target["id"] for target in body["targets"]]
    assert "来自归档" in body["message"]
    assert "📧" in body["message"]
    assert "💡 理由" in body["message"]


def test_topic_alias_auto_approves_after_repeat(api_factory) -> None:
    """LLM 反复确认的新标签会自动转为规则别名。"""
    import asyncio

    from app.services import email_recommend

    _, _, factory = api_factory

    async def run() -> tuple[str, int]:
        async with factory() as session:
            for index in range(3):
                await email_recommend._record_alias_suggestions(
                    session,
                    [
                        {
                            "tag": "具身智能",
                            "canonical_topic": "ai",
                            "parent_topic": "academic",
                            "polarity": "like",
                            "confidence": 0.95,
                        }
                    ],
                    f"email-{index}",
                )
            await session.commit()
            aliases = await email_recommend.load_topic_aliases(session)
            topic = next(
                item for item in aliases["具身智能"] if item == "ai"
            )
            return topic, len(aliases["具身智能"])

    assert asyncio.run(run()) == ("ai", 1)


def test_new_mail_query_uses_recent_window(api_factory) -> None:
    """“有新邮件吗”看最近新到邮件，不把“新”当关键词。"""
    client, sender, factory = api_factory
    tokens = register_user((client, sender), "search-new@example.com")
    headers = auth_headers(tokens)
    _bind(client, sender, headers, "search-new-box@example.com")
    _seed_search_emails(factory, "search-new-box@example.com")

    body = client.post(
        "/chat/command",
        json={"text": "有新邮件吗"},
        headers=headers,
    ).json()
    assert body["task"] == "email"
    assert body["affected"] == 1
    assert "奖学金通知" in body["message"]


def test_email_delete_uses_last_search_target(api_factory) -> None:
    """邮件列表后说“删掉这封”要删邮件，不能落到日程删除。"""
    client, sender, factory = api_factory
    tokens = register_user((client, sender), "search-del@example.com")
    headers = auth_headers(tokens)
    _bind(client, sender, headers, "search-del-box@example.com")
    _, normal_id, _ = _seed_search_emails(factory, "search-del-box@example.com")

    first = client.post(
        "/chat/command",
        json={"text": "社团邮件"},
        headers=headers,
    ).json()
    session_id = first["session_id"]
    assert first["targets"][0]["id"] == normal_id

    deleted = client.post(
        "/chat/command",
        json={"text": "删掉这封", "session_id": session_id},
        headers=headers,
    ).json()
    assert deleted["task"] == "email"
    assert deleted["needs_confirmation"] is True
    assert deleted["targets"][0]["id"] == normal_id

    confirmed = client.post(
        "/chat/command",
        json={"text": "删掉这封", "session_id": session_id, "confirm": True},
        headers=headers,
    ).json()
    assert confirmed["affected"] == 1

    async def check() -> str:
        async with factory() as session:
            email = await session.get(Email, normal_id)
            return email.status if email else ""

    assert asyncio.run(check()) == "deleted"


def test_context_delete_without_target_asks_instead_of_calendar(
    api_factory,
) -> None:
    """没有可定位对象时，“删掉它”应先问对象，不能默认删日程。"""
    client, sender, _ = api_factory
    tokens = register_user((client, sender), "search-del-ambiguous@example.com")
    headers = auth_headers(tokens)

    body = client.post(
        "/chat/command",
        json={"text": "删掉它"},
        headers=headers,
    ).json()
    assert body["task"] == "chat"
    assert "邮件、日程、计划" in body["message"]


def test_email_detail_uses_last_search_target(api_factory) -> None:
    """邮件列表后说“详情”应回到上一封邮件。"""
    client, sender, factory = api_factory
    tokens = register_user((client, sender), "search-detail@example.com")
    headers = auth_headers(tokens)
    _bind(client, sender, headers, "search-detail-box@example.com")
    _, normal_id, _ = _seed_search_emails(factory, "search-detail-box@example.com")

    first = client.post(
        "/chat/command",
        json={"text": "社团邮件"},
        headers=headers,
    ).json()
    body = client.post(
        "/chat/command",
        json={"text": "详情", "session_id": first["session_id"]},
        headers=headers,
    ).json()
    assert body["task"] == "email"
    assert body["targets"][0]["id"] == normal_id
    assert "社团活动" in body["message"]


def test_update_after_email_does_not_route_to_calendar(api_factory) -> None:
    """邮件列表后“改到四点”不应就近变成改日程。"""
    client, sender, factory = api_factory
    tokens = register_user((client, sender), "search-update-context@example.com")
    headers = auth_headers(tokens)
    _bind(client, sender, headers, "search-update-context-box@example.com")
    _seed_search_emails(factory, "search-update-context-box@example.com")

    first = client.post(
        "/chat/command",
        json={"text": "社团邮件"},
        headers=headers,
    ).json()
    body = client.post(
        "/chat/command",
        json={"text": "改到下午四点", "session_id": first["session_id"]},
        headers=headers,
    ).json()
    assert body["task"] != "calendar"
