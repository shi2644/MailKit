"""`process_inbound` 端到端测试：队列消息 → 归属 → 完整邮件入库。"""

import asyncio
import base64
from datetime import UTC, datetime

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
from worker.app.pipeline.processor import process_inbound

FORWARDED_RAW = """From: User <user@example.com>
To: cove@qq.com
Subject: Fwd: 奖学金申请
Message-ID: <outer-900@qq.com>
Date: Fri, 15 Nov 2026 08:30:00 +0800
MIME-Version: 1.0
Content-Type: multipart/mixed; boundary="outer"

--outer
Content-Type: text/plain; charset=utf-8

请见下方。

发件人: Minerva College <minerva@cuhk.edu.cn>
发送时间: Friday, 15 November 2026 08:20:00
主题: 奖学金申请

请于本周五前提交材料。
--outer
Content-Type: application/pdf; name="notice.pdf"
Content-Disposition: attachment; filename="notice.pdf"

PDFDATA
--outer--
""".encode()


class FakeGuard:
    """内存版未绑定地址守卫。"""

    async def is_blacklisted(self, address: str) -> bool:
        return False

    async def register(self, address: str) -> tuple[int, bool]:
        return 1, False


def _payload(raw: bytes, uid: str = "900") -> dict[str, object]:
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


def test_process_inbound_saves_email_for_bound_user() -> None:
    """外层发件人已绑定时，完整邮件应入库并归属到该用户邮箱。"""

    async def run() -> None:
        engine, factory = await _prepare()
        async with factory() as session:
            user = await _bind_user(session)

            result = await process_inbound(
                _payload(FORWARDED_RAW), session=session, guard=FakeGuard()
            )

            assert result.user is not None
            assert result.user.user_id == user.id
            assert result.email_id is not None
            assert result.duplicate is False

            email = await session.get(Email, result.email_id)
            attachments = (
                await session.scalars(
                    select(EmailAttachment).where(
                        EmailAttachment.email_id == result.email_id
                    )
                )
            ).all()

            assert email is not None
            assert email.subject == "奖学金申请"
            assert email.sender_address == "minerva@cuhk.edu.cn"
            assert email.body_text == "请于本周五前提交材料。"
            assert email.provider_message_id == "<outer-900@qq.com>"
            assert email.has_attachments is True
            assert len(attachments) == 1
            assert attachments[0].filename == "notice.pdf"
        await engine.dispose()

    asyncio.run(run())


def test_process_inbound_marks_duplicate_delivery() -> None:
    """同一封邮件重复投递时只入库一次，第二次标记 duplicate。"""

    async def run() -> None:
        engine, factory = await _prepare()
        async with factory() as session:
            await _bind_user(session)
            payload = _payload(FORWARDED_RAW)

            first = await process_inbound(payload, session=session, guard=FakeGuard())
            second = await process_inbound(payload, session=session, guard=FakeGuard())

            count = await session.scalar(select(func.count()).select_from(Email))

            assert first.duplicate is False
            assert second.duplicate is True
            assert second.email_id == first.email_id
            assert count == 1
        await engine.dispose()

    asyncio.run(run())


ALIAS_FORWARDED_RAW = """From: "Test User (SSE,202600000)" <alias@example.com>
To: cove@qq.com
Subject: Fwd: alias mailbox
Message-ID: <outer-901@qq.com>
Date: Sat, 15 Nov 2026 09:00:00 +0800
MIME-Version: 1.0
Content-Type: text/plain; charset=utf-8

请见下方。

发件人: Minerva College <minerva@cuhk.edu.cn>
发送时间: Saturday, 15 November 2026 08:50:00
主题: alias mailbox

请查收。
""".encode()

CANONICAL_ALIAS_RAW = """From: "Test User" <alias@example.com>
To: cove@qq.com
Subject: Fwd: alias mailbox again
Message-ID: <outer-902@qq.com>
Date: Sat, 15 Nov 2026 10:00:00 +0800
MIME-Version: 1.0
Content-Type: text/plain; charset=utf-8

请见下方。

发件人: Minerva College <minerva@cuhk.edu.cn>
发送时间: Saturday, 15 November 2026 09:50:00
主题: alias mailbox again

再次查收。
""".encode()


def test_process_inbound_matches_name_address_by_display_id() -> None:
    """姓名地址 + 显示名学号可匹配到绑定邮箱，但普通邮件不写别名。"""

    async def run() -> None:
        engine, factory = await _prepare()
        async with factory() as session:
            user = User(login_email="login@example.com", display_name="Test User")
            session.add(user)
            await session.flush()
            mailbox = Mailbox(
                user_id=user.id,
                provider="outlook",
                address="test@example.com",
                status="active",
            )
            session.add(mailbox)
            await session.commit()

            result = await process_inbound(
                _payload(ALIAS_FORWARDED_RAW, uid="901"),
                session=session,
                guard=FakeGuard(),
            )

            email = await session.get(Email, result.email_id)
            alias = await session.scalar(
                select(MailboxAlias).where(
                    MailboxAlias.address == "alias@example.com"
                )
            )

            assert result.user is not None
            assert result.user.user_id == user.id
            assert email is not None
            assert email.mailbox_id == mailbox.id
            assert alias is None
        await engine.dispose()

    asyncio.run(run())


def test_process_inbound_reuses_learned_alias_without_display_id() -> None:
    """测试邮件学到的别名，在显示名没有学号时仍可精确匹配。"""

    async def run() -> None:
        engine, factory = await _prepare()
        async with factory() as session:
            user = User(login_email="login@example.com")
            session.add(user)
            await session.flush()
            mailbox = Mailbox(
                user_id=user.id,
                provider="outlook",
                address="test@example.com",
                status="active",
            )
            session.add(mailbox)
            await session.flush()
            session.add(
                MailboxAlias(
                    mailbox_id=mailbox.id,
                    address="alias@example.com",
                    source="test_binding",
                    last_seen_at=datetime.now(UTC),
                )
            )
            await session.commit()

            second = await process_inbound(
                _payload(CANONICAL_ALIAS_RAW, uid="902"),
                session=session,
                guard=FakeGuard(),
            )

            second_email = await session.get(Email, second.email_id)
            alias_count = await session.scalar(
                select(func.count()).select_from(MailboxAlias)
            )
            alias = await session.scalar(select(MailboxAlias))

            assert second.user is not None
            assert second_email is not None
            assert second_email.mailbox_id == mailbox.id
            # 普通邮件可以使用别名，但不会新增或改写关联。
            assert alias_count == 1
            assert alias is not None
            assert alias.source == "test_binding"
        await engine.dispose()

    asyncio.run(run())


def test_process_inbound_saves_unbound_mail() -> None:
    """外层发件人未绑定时不写 emails，只留档到 unbound_emails。"""

    async def run() -> None:
        engine, factory = await _prepare()
        async with factory() as session:
            result = await process_inbound(
                _payload(FORWARDED_RAW), session=session, guard=FakeGuard()
            )

            email_count = await session.scalar(
                select(func.count()).select_from(Email)
            )
            unbound_count = await session.scalar(
                select(func.count()).select_from(UnboundEmail)
            )

            assert result.user is None
            assert result.email_id is None
            assert email_count == 0
            assert unbound_count == 1
        await engine.dispose()

    asyncio.run(run())
