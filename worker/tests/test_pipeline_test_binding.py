"""绑定测试邮件识别测试；使用内存 SQLite。"""

import asyncio
from datetime import UTC, datetime, timedelta

from shared.db.models import (
    Base,
    Mailbox,
    MailboxAlias,
    MailboxTestBinding,
    User,
)
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine
from worker.app.pipeline.parser import ForwardedMail, RestoredMail
from worker.app.pipeline.test_binding import (
    find_test_token,
    handle_test_binding,
)

ADDRESS = "202600000@link.cuhk.edu.hk"
FORWARDER = "alias@example.com"
TOKEN = f"MAILCUE-TEST-{'a' * 32}"


def _forwarded(forwarder: str, token: str | None) -> ForwardedMail:
    """构造一封转发邮件；token 为 None 时是普通邮件。"""
    suffix = f" {token}" if token else ""
    body = f"测试编号：{token}" if token else "普通邮件正文"
    return ForwardedMail(
        uid="900",
        forwarder_address=forwarder,
        forwarder_name="Test User (SSE,202600000)",
        original=RestoredMail(
            sender_name="MailKit",
            sender_address="noreply@example.com",
            subject=f"MailKit binding test{suffix}",
            body_text=body,
        ),
        raw_mime=b"",
    )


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
                MailboxTestBinding.__table__,
            ],
        )
    return engine, async_sessionmaker(engine, expire_on_commit=False)


async def _create_test(session, token: str = TOKEN, minutes: int = 15) -> User:
    """创建用户与待处理测试记录。"""
    user = User(login_email="owner@example.com", display_name="Test User")
    session.add(user)
    await session.flush()
    session.add(
        MailboxTestBinding(
            user_id=user.id,
            address=ADDRESS,
            provider="outlook",
            token=token,
            status="pending",
            expires_at=datetime.now(UTC) + timedelta(minutes=minutes),
        )
    )
    await session.commit()
    return user


def test_find_test_token_in_subject_or_body() -> None:
    """主题与正文中的测试编号都能识别。"""
    assert find_test_token(_forwarded(FORWARDER, TOKEN)) == TOKEN
    assert find_test_token(_forwarded(FORWARDER, None)) is None


def test_test_mail_activates_mailbox_and_records_alias() -> None:
    """测试邮件成功后创建有效邮箱，并记录不同名地址的关联。"""

    async def run() -> None:
        engine, factory = await _prepare()
        async with factory() as session:
            user = await _create_test(session)

            result = await handle_test_binding(
                session, _forwarded(FORWARDER, TOKEN)
            )

            mailbox = await session.scalar(select(Mailbox))
            alias = await session.scalar(select(MailboxAlias))
            binding = await session.scalar(select(MailboxTestBinding))

            assert result is not None
            assert result.matched is True
            assert result.status == "succeeded"
            assert result.user is not None
            assert result.user.user_id == user.id
            assert mailbox is not None
            assert mailbox.address == ADDRESS
            assert mailbox.status == "active"
            assert mailbox.user_id == user.id
            assert alias is not None
            assert alias.address == FORWARDER
            assert alias.mailbox_id == mailbox.id
            assert alias.source == "test_binding"
            assert binding is not None
            assert binding.status == "succeeded"
            assert binding.forwarder_address == FORWARDER
        await engine.dispose()

    asyncio.run(run())


def test_same_address_test_does_not_create_alias() -> None:
    """外层地址与绑定地址相同时不产生多余别名。"""

    async def run() -> None:
        engine, factory = await _prepare()
        async with factory() as session:
            await _create_test(session)

            result = await handle_test_binding(
                session, _forwarded(ADDRESS, TOKEN)
            )

            aliases = await session.scalar(
                select(func.count()).select_from(MailboxAlias)
            )

            assert result is not None
            assert result.status == "succeeded"
            assert aliases == 0
        await engine.dispose()

    asyncio.run(run())


def test_unknown_token_is_skipped() -> None:
    """未登记的测试编号不创建邮箱，也不按普通邮件处理。"""

    async def run() -> None:
        engine, factory = await _prepare()
        async with factory() as session:
            result = await handle_test_binding(
                session, _forwarded(FORWARDER, TOKEN)
            )

            mailboxes = await session.scalar(
                select(func.count()).select_from(Mailbox)
            )

            assert result is not None
            assert result.matched is True
            assert result.status == "unknown"
            assert mailboxes == 0
        await engine.dispose()

    asyncio.run(run())


def test_expired_test_is_marked_expired() -> None:
    """超过有效期的测试邮件只标记过期，不创建邮箱。"""

    async def run() -> None:
        engine, factory = await _prepare()
        async with factory() as session:
            await _create_test(session, minutes=-1)

            result = await handle_test_binding(
                session, _forwarded(FORWARDER, TOKEN)
            )

            binding = await session.scalar(select(MailboxTestBinding))
            mailboxes = await session.scalar(
                select(func.count()).select_from(Mailbox)
            )

            assert result is not None
            assert result.status == "expired"
            assert binding is not None
            assert binding.status == "expired"
            assert mailboxes == 0
        await engine.dispose()

    asyncio.run(run())


def test_regular_mail_is_not_test_binding() -> None:
    """普通邮件不进入测试绑定分支。"""

    async def run() -> None:
        engine, factory = await _prepare()
        async with factory() as session:
            result = await handle_test_binding(
                session, _forwarded(FORWARDER, None)
            )
            assert result is None
        await engine.dispose()

    asyncio.run(run())
