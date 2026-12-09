"""收件人归属与未绑定保护测试；使用内存 SQLite 与内存守卫。"""

import asyncio

from shared.db.models import (
    Base,
    EmailBlacklist,
    Mailbox,
    MailboxAlias,
    UnboundEmail,
    User,
)
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine
from worker.app.pipeline.parser import ForwardedMail, RestoredMail
from worker.app.pipeline.processor import resolve_inbound


class FakeGuard:
    """内存版未绑定地址守卫。"""

    def __init__(self, threshold: int = 3) -> None:
        self._threshold = threshold
        self.counts: dict[str, int] = {}
        self.blacklisted: set[str] = set()

    async def is_blacklisted(self, address: str) -> bool:
        return address in self.blacklisted

    async def register(self, address: str) -> tuple[int, bool]:
        count = self.counts.get(address, 0) + 1
        self.counts[address] = count
        if count >= self._threshold:
            self.blacklisted.add(address)
            return count, True
        return count, False


def _forwarded(
    uid: str,
    forwarder: str,
    recipient: str | None = None,
    forwarder_name: str | None = None,
) -> ForwardedMail:
    """构造一封待归属的邮件；归属只看外层发件人。"""
    recipients = (recipient,) if recipient else ()
    return ForwardedMail(
        uid=uid,
        forwarder_address=forwarder,
        forwarder_name=forwarder_name,
        original=RestoredMail(
            sender_name="Alice",
            sender_address="alice@example.com",
            subject="hello",
            body_text="body",
            recipient_addresses=recipients,
        ),
        raw_mime=b"raw-mime",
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
                EmailBlacklist.__table__,
                UnboundEmail.__table__,
            ],
        )
    return engine, async_sessionmaker(engine, expire_on_commit=False)


def test_resolve_inbound_returns_bound_user() -> None:
    """收件人已绑定时返回用户信息并填充 user_id。"""

    async def run() -> None:
        engine, factory = await _prepare()
        async with factory() as session:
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

            resolution = await resolve_inbound(
                _forwarded("100", "user@example.com", "minerva@example.com"),
                session=session,
                guard=FakeGuard(),
            )

            assert resolution.user is not None
            assert resolution.user.user_id == user.id
            assert resolution.mail.user_id == user.id
            assert resolution.blacklisted_addresses == ()
        await engine.dispose()

    asyncio.run(run())


def test_resolve_inbound_does_not_learn_alias() -> None:
    """普通邮件即使按显示名学号匹配，也不能写别名关联。"""

    async def run() -> None:
        engine, factory = await _prepare()
        async with factory() as session:
            user = User(login_email="login@example.com")
            session.add(user)
            await session.flush()
            session.add(
                Mailbox(
                    user_id=user.id,
                    provider="outlook",
                    address="202600000@link.cuhk.edu.hk",
                    status="active",
                )
            )
            await session.commit()

            resolution = await resolve_inbound(
                _forwarded(
                    "150",
                    "alias@example.com",
                    forwarder_name="Test User (SSE,202600000)",
                ),
                session=session,
                guard=FakeGuard(),
            )
            aliases = await session.scalar(
                select(func.count()).select_from(MailboxAlias)
            )

            assert resolution.user is not None
            assert aliases == 0
        await engine.dispose()

    asyncio.run(run())


def test_resolve_inbound_blacklists_after_three_hits() -> None:
    """同一未绑定地址第 3 次出现时写入黑名单。"""

    async def run() -> None:
        engine, factory = await _prepare()
        async with factory() as session:
            guard = FakeGuard()
            for index in range(3):
                await resolve_inbound(
                    _forwarded(
                        str(200 + index),
                        "unknown@example.com",
                        "minerva@example.com",
                    ),
                    session=session,
                    guard=guard,
                )

            entry = await session.scalar(
                select(EmailBlacklist).where(
                    EmailBlacklist.address == "unknown@example.com"
                )
            )
            saved = await session.scalar(
                select(func.count()).select_from(UnboundEmail)
            )

            assert entry is not None
            assert entry.hit_count == 3
            assert guard.blacklisted == {"unknown@example.com"}
            assert saved == 3
        await engine.dispose()

    asyncio.run(run())


def test_resolve_inbound_saves_mail_when_address_blacklisted() -> None:
    """已拉黑地址的邮件仍要留档，不能静默丢弃。"""

    async def run() -> None:
        engine, factory = await _prepare()
        async with factory() as session:
            guard = FakeGuard()
            guard.blacklisted.add("unknown@example.com")

            resolution = await resolve_inbound(
                _forwarded("400", "unknown@example.com"),
                session=session,
                guard=guard,
            )

            saved = await session.scalar(
                select(func.count()).select_from(UnboundEmail)
            )

            assert resolution.user is None
            assert resolution.blacklisted_addresses == ("unknown@example.com",)
            assert guard.counts == {}
            assert saved == 1
        await engine.dispose()

    asyncio.run(run())


def test_resolve_inbound_ignores_recipient_for_ownership() -> None:
    """头块收件人即使绑定了用户，也不能代替外层发件人。"""

    async def run() -> None:
        engine, factory = await _prepare()
        async with factory() as session:
            user = User(login_email="login@example.com")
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

            guard = FakeGuard()
            resolution = await resolve_inbound(
                _forwarded("300", "unknown@example.com", "user@example.com"),
                session=session,
                guard=guard,
            )

            assert resolution.user is None
            assert guard.counts == {"unknown@example.com": 1}
        await engine.dispose()

    asyncio.run(run())


def test_resolve_inbound_without_forwarder_does_nothing() -> None:
    """取不到外层发件人时不归属、不计数。"""

    async def run() -> None:
        engine, factory = await _prepare()
        async with factory() as session:
            guard = FakeGuard()
            resolution = await resolve_inbound(
                _forwarded("301", "", "user@example.com"),
                session=session,
                guard=guard,
            )

            assert resolution.user is None
            assert guard.counts == {}
        await engine.dispose()

    asyncio.run(run())
