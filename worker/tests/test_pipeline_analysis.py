"""原始正文哈希与 AI 分析缓存复用测试；使用内存 SQLite。"""

import asyncio
import base64
import hashlib

from shared.contracts.queue_messages import AssessmentRequest
from shared.db.models import (
    Base,
    Email,
    EmailAnalysisCache,
    EmailAttachment,
    EmailBlacklist,
    Mailbox,
    MailboxAlias,
    UnboundEmail,
    User,
)
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine
from worker.app.pipeline.analysis import (
    original_body_sha256,
    store_analysis_result,
)
from worker.app.pipeline.parser import ForwardedMail, RestoredMail
from worker.app.pipeline.processor import process_inbound

ORIGINAL_BODY = "请于本周五前提交材料。"

FORWARDED_RAW = f"""From: User <user@example.com>
To: cove@qq.com
Subject: Fwd: 奖学金申请
Message-ID: <outer-910@qq.com>
Date: Fri, 15 Nov 2026 08:30:00 +0800
MIME-Version: 1.0
Content-Type: text/plain; charset=utf-8

请见下方。

发件人: Minerva College <minerva@cuhk.edu.cn>
发送时间: Friday, 15 November 2026 08:20:00
主题: 奖学金申请

{ORIGINAL_BODY}
""".encode()


class FakeGuard:
    """内存版未绑定地址守卫。"""

    async def is_blacklisted(self, address: str) -> bool:
        return False

    async def register(self, address: str) -> tuple[int, bool]:
        return 1, False


class CollectingPublisher:
    """记录研判任务的发布器。"""

    def __init__(self) -> None:
        self.requests: list[AssessmentRequest] = []

    async def publish(self, request: AssessmentRequest) -> str:
        self.requests.append(request)
        return f"{len(self.requests)}-0"


class FailingPublisher:
    """模拟 Redis 不可用的发布器。"""

    async def publish(self, request: AssessmentRequest) -> str:
        raise RuntimeError("redis unavailable")


def _payload(raw: bytes = FORWARDED_RAW, uid: str = "910") -> dict[str, object]:
    """构造一条合法的 mail.ingested 消息体。"""
    return {
        "schema_version": 1,
        "source": "qq:cove@qq.com",
        "mailbox": "INBOX",
        "uid": uid,
        "raw_b64": base64.b64encode(raw).decode("ascii"),
        "ingested_at": "2026-11-15T00:30:00+00:00",
        "size_bytes": len(raw),
    }


async def _prepare():
    """创建内存数据库与会话工厂。"""
    engine = create_async_engine("sqlite+aiosqlite:///:memory:")
    async with engine.begin() as connection:
        await connection.run_sync(
            Base.metadata.create_all,
            tables=[
                User.__table__,
                Mailbox.__table__,
                MailboxAlias.__table__,
                Email.__table__,
                EmailAnalysisCache.__table__,
                EmailAttachment.__table__,
                EmailBlacklist.__table__,
                UnboundEmail.__table__,
            ],
        )
    return engine, async_sessionmaker(engine, expire_on_commit=False)


async def _bind_user(session) -> User:
    """创建用户并绑定 user@example.com。"""
    user = User(login_email="login@example.com", display_name="Luo")
    session.add(user)
    await session.flush()
    session.add(
        Mailbox(
            user_id=user.id,
            provider="qq",
            address="user@example.com",
            status="active",
        )
    )
    await session.commit()
    return user


def _sha256(text: str) -> str:
    """计算文本的 SHA-256，测试用。"""
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def test_original_body_sha256_uses_restored_body() -> None:
    """哈希应基于转发前的原始正文，并规范化换行。"""
    forwarded = ForwardedMail(
        uid="1",
        forwarder_address="user@example.com",
        original=RestoredMail(
            sender_name="Alice",
            sender_address="alice@example.com",
            subject="hello",
            body_text=f"  {ORIGINAL_BODY}\r\n",
        ),
    )

    assert original_body_sha256(forwarded) == _sha256(ORIGINAL_BODY)


def test_original_body_sha256_falls_back_to_subject_when_body_empty() -> None:
    """正文为空时用主题兜底，避免所有空正文邮件同哈希。"""
    forwarded = ForwardedMail(
        uid="1",
        forwarder_address="user@example.com",
        original=RestoredMail(
            sender_name=None,
            sender_address="alice@example.com",
            subject="只有 HTML 正文",
            body_text="  ",
        ),
    )

    assert original_body_sha256(forwarded) == _sha256("subject:只有 HTML 正文")


def test_process_inbound_stores_hash_and_publishes_assessment() -> None:
    """哈希未命中时：写入哈希字段并投递研判任务。"""

    async def run() -> None:
        engine, factory = await _prepare()
        async with factory() as session:
            user = await _bind_user(session)
            publisher = CollectingPublisher()

            result = await process_inbound(
                _payload(), session=session, guard=FakeGuard(), publisher=publisher
            )

            email = await session.get(Email, result.email_id)

            assert email is not None
            assert email.body_sha256 == _sha256(ORIGINAL_BODY)
            assert email.analysis_source is None
            assert email.analysis_json is None
            assert result.analysis_reused is False
            assert result.assessment_published is True
            assert len(publisher.requests) == 1
            request = publisher.requests[0]
            assert request.email_id == result.email_id
            assert request.user_id == user.id
            assert request.body_sha256 == _sha256(ORIGINAL_BODY)
        await engine.dispose()

    asyncio.run(run())


def test_process_inbound_reuses_cached_analysis() -> None:
    """哈希命中缓存时：直接复用分析结果，不再投递研判任务。"""

    async def run() -> None:
        engine, factory = await _prepare()
        async with factory() as session:
            await _bind_user(session)
            cached = {"importance": "important", "summary": "奖学金申请"}
            await store_analysis_result(
                session,
                body_sha256=_sha256(ORIGINAL_BODY),
                analysis=cached,
                model_version="test-model",
            )
            await session.commit()
            publisher = CollectingPublisher()

            result = await process_inbound(
                _payload(), session=session, guard=FakeGuard(), publisher=publisher
            )

            email = await session.get(Email, result.email_id)
            cache = await session.scalar(select(EmailAnalysisCache))

            assert email is not None
            assert email.body_sha256 == _sha256(ORIGINAL_BODY)
            assert email.analysis_json == cached
            assert email.analysis_source == "cache"
            assert result.analysis_reused is True
            assert result.assessment_published is False
            assert publisher.requests == []
            assert cache is not None
            assert cache.hit_count == 1
        await engine.dispose()

    asyncio.run(run())


def test_process_inbound_republishes_assessment_after_failed_publish() -> None:
    """发布失败后重投同一条消息：不重复入库，但会补发研判任务。"""

    async def run() -> None:
        engine, factory = await _prepare()
        async with factory() as session:
            await _bind_user(session)

            try:
                await process_inbound(
                    _payload(),
                    session=session,
                    guard=FakeGuard(),
                    publisher=FailingPublisher(),
                )
            except RuntimeError:
                pass
            else:
                raise AssertionError("发布失败应向上抛出，让 consumer 不 ack")

            email_count = await session.scalar(
                select(func.count()).select_from(Email)
            )
            assert email_count == 1

            publisher = CollectingPublisher()
            retry = await process_inbound(
                _payload(), session=session, guard=FakeGuard(), publisher=publisher
            )

            email = await session.get(Email, retry.email_id)

            assert retry.duplicate is True
            assert retry.assessment_published is True
            assert len(publisher.requests) == 1
            assert email is not None
            assert email.body_sha256 == _sha256(ORIGINAL_BODY)
        await engine.dispose()

    asyncio.run(run())


def test_store_analysis_result_updates_existing_entry() -> None:
    """同一哈希重复回写时更新结果，不产生新记录。"""

    async def run() -> None:
        engine, factory = await _prepare()
        async with factory() as session:
            body_hash = _sha256(ORIGINAL_BODY)
            await store_analysis_result(
                session, body_sha256=body_hash, analysis={"v": 1}
            )
            await session.commit()
            await store_analysis_result(
                session,
                body_sha256=body_hash,
                analysis={"v": 2},
                model_version="m2",
            )
            await session.commit()

            count = await session.scalar(
                select(func.count()).select_from(EmailAnalysisCache)
            )
            entry = await session.scalar(select(EmailAnalysisCache))

            assert count == 1
            assert entry is not None
            assert entry.analysis == {"v": 2}
            assert entry.model_version == "m2"
        await engine.dispose()

    asyncio.run(run())
