"""历史发件人修复测试；使用内存 SQLite 与 snippet 样本。"""

import asyncio
from datetime import UTC, datetime

from shared.db.models import Base, Email
from sqlalchemy import select
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine
from worker.app.repair_senders import (
    recipients_from_snippet,
    repair_emails,
    sender_from_snippet,
)

RECEIVED_AT = datetime(2026, 11, 23, 9, 0, tzinfo=UTC)

SNIPPET_CN = (
    "\n________________________________\n\n"
    "发件人: Longfeng Forum <longfengforum@cuhk.edu.cn>\n"
    "已发送: 2026年11月23日星期一 17:05:05 (UTC+08:00) Beijing\n"
    "收件人: All Students <OALLStudents@link.cuhk.edu.cn>\n"
    "主题: 研讨会通知\n\nDear All,\n"
)

SNIPPET_EN = "From: Alice <alice@example.com>\nSent: Monday\n\nHello\n"


def test_sender_from_snippet_variants() -> None:
    """应兼容中英文发件人行；没有邮箱地址时视为未命中。"""
    assert sender_from_snippet(SNIPPET_CN) == (
        "Longfeng Forum",
        "longfengforum@cuhk.edu.cn",
    )
    assert sender_from_snippet(SNIPPET_EN) == ("Alice", "alice@example.com")
    assert sender_from_snippet("普通正文，没有转发头。") is None
    assert sender_from_snippet("发件人: Music Library\n主题: x") is None
    assert sender_from_snippet(None) is None


def test_sender_from_compacted_snippet() -> None:
    """线上 snippet 是压缩空白后的单行文本，也应能解析出原始发件人。"""
    compacted = (
        "________________________________ "
        "发件人: Longfeng Forum <longfengforum@cuhk.edu.cn> "
        "已发送: 2026年11月23日星期一 17:05:05 (UTC+08:00) Beijing "
        "主题: 研讨会通知 Dear All, You are cordially invited."
    )

    assert sender_from_snippet(compacted) == (
        "Longfeng Forum",
        "longfengforum@cuhk.edu.cn",
    )
    assert recipients_from_snippet(compacted, None) == ()


def test_recipients_from_snippet_excludes_sender() -> None:
    """收件人应去重并剔除与原发件人相同的地址。"""
    assert recipients_from_snippet(
        SNIPPET_CN, "longfengforum@cuhk.edu.cn"
    ) == ("oallstudents@link.cuhk.edu.cn",)
    assert recipients_from_snippet("没有收件人", None) == ()


async def _prepare():
    """创建只含 emails 表的内存数据库。"""
    engine = create_async_engine("sqlite+aiosqlite:///:memory:")
    async with engine.begin() as connection:
        await connection.run_sync(
            Base.metadata.create_all, tables=[Email.__table__]
        )
    return engine, async_sessionmaker(engine, expire_on_commit=False)


def test_repair_emails_updates_sender_and_recipients() -> None:
    """命中发件人行时覆盖 sender；无命中时保留原值；收件人为空时补齐。"""

    async def run() -> None:
        engine, factory = await _prepare()
        async with factory() as session:
            broken = Email(
                mailbox_id="mailbox-1",
                provider_message_id="<a@qq>",
                subject="研讨会通知",
                sender_name="Haoyu Shi",
                sender_address="alias@example.com",
                recipients=None,
                received_at=RECEIVED_AT,
                snippet=SNIPPET_CN,
            )
            plain = Email(
                mailbox_id="mailbox-1",
                provider_message_id="<b@qq>",
                subject="普通邮件",
                sender_name="Alice",
                sender_address="alice@example.com",
                recipients=None,
                received_at=RECEIVED_AT,
                snippet="没有转发头的正文。",
            )
            session.add_all([broken, plain])
            await session.commit()

            stats = await repair_emails(session, apply=False)
            assert stats.scanned == 2
            assert stats.sender_updated == 1
            assert stats.recipients_updated == 1
            stored = await session.scalar(
                select(Email).where(Email.provider_message_id == "<a@qq>")
            )
            assert stored is not None
            assert stored.sender_address == "alias@example.com"

            stats = await repair_emails(session, apply=True)
            assert stats.sender_updated == 1
            assert stats.recipients_updated == 1

            repaired = await session.scalar(
                select(Email).where(Email.provider_message_id == "<a@qq>")
            )
            untouched = await session.scalar(
                select(Email).where(Email.provider_message_id == "<b@qq>")
            )
            assert repaired is not None
            assert repaired.sender_name == "Longfeng Forum"
            assert repaired.sender_address == "longfengforum@cuhk.edu.cn"
            assert repaired.recipients == ["oallstudents@link.cuhk.edu.cn"]
            assert untouched is not None
            assert untouched.sender_address == "alice@example.com"
            assert untouched.recipients is None

            again = await repair_emails(session, apply=True)
            assert again.sender_updated == 0
            assert again.recipients_updated == 0
        await engine.dispose()

    asyncio.run(run())
