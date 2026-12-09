"""未绑定邮件与黑名单的数据库读写测试；使用内存 SQLite。"""

import asyncio
from datetime import UTC, datetime

from shared.db.models import (
    Base,
    Email,
    EmailAttachment,
    EmailBlacklist,
    Mailbox,
    MailboxAlias,
    UnboundEmail,
    User,
)
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine
from worker.app.pipeline.parser import (
    ForwardedAttachment,
    ForwardedMail,
    RestoredMail,
)
from worker.app.pipeline.storage import (
    find_bound_user,
    find_bound_user_by_display_ids,
    save_blacklist_entry,
    save_email,
    save_unbound_email,
    student_ids_from_display_name,
)


def _forwarded(uid: str, address: str) -> ForwardedMail:
    """构造一封未绑定邮件。"""
    return ForwardedMail(
        uid=uid,
        forwarder_address="forwarder@example.com",
        original=RestoredMail(
            sender_name="Alice",
            sender_address="alice@example.com",
            subject="hello",
            body_text="body",
            recipient_addresses=(address,),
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
                Email.__table__,
                EmailAttachment.__table__,
                EmailBlacklist.__table__,
                UnboundEmail.__table__,
            ],
        )
    return engine, async_sessionmaker(engine, expire_on_commit=False)


def test_find_bound_user_ignores_unbound_mailbox() -> None:
    """已解绑的邮箱不应命中用户。"""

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
                    address="gone@example.com",
                    status="active",
                    unbound_at=datetime.now(UTC),
                )
            )
            await session.commit()

            assert await find_bound_user(session, ("gone@example.com",)) is None
        await engine.dispose()

    asyncio.run(run())


def test_find_bound_user_returns_active_mailbox() -> None:
    """active 且未解绑的邮箱应返回用户信息。"""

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
                    address="User@Example.com",
                    status="active",
                )
            )
            await session.commit()

            bound = await find_bound_user(session, ("user@example.com",))

            assert bound is not None
            assert bound.user_id == user.id
            assert bound.address == "user@example.com"
            assert bound.display_name == "Luo"
        await engine.dispose()

    asyncio.run(run())


def test_save_unbound_email_is_idempotent() -> None:
    """同一 (uid, address) 重复保存只产生一条记录。"""

    async def run() -> None:
        engine, factory = await _prepare()
        async with factory() as session:
            forwarded = _forwarded("100", "unknown@example.com")
            await save_unbound_email(session, forwarded, "unknown@example.com")
            await save_unbound_email(session, forwarded, "unknown@example.com")
            await session.commit()

            count = await session.scalar(
                select(func.count()).select_from(UnboundEmail)
            )
            assert count == 1
        await engine.dispose()

    asyncio.run(run())


async def _create_bound_user(session, address: str = "user@example.com"):
    """创建用户与绑定邮箱，返回归属信息。"""
    user = User(login_email="login@example.com", display_name="Luo")
    session.add(user)
    await session.flush()
    session.add(
        Mailbox(
            user_id=user.id,
            provider="qq",
            address=address,
            status="active",
        )
    )
    await session.commit()
    bound = await find_bound_user(session, (address,))
    assert bound is not None
    return bound


def test_save_email_persists_complete_mail() -> None:
    """命中用户后应写入完整邮件与附件，并归属到绑定邮箱。"""

    async def run() -> None:
        engine, factory = await _prepare()
        async with factory() as session:
            bound = await _create_bound_user(session)
            forwarded = ForwardedMail(
                uid="500",
                forwarder_address="user@example.com",
                original=RestoredMail(
                    sender_name="Minerva College",
                    sender_address="minerva@cuhk.edu.cn",
                    subject="奖学金申请",
                    body_text="请于本周五前提交材料。",
                    recipient_addresses=("user@example.com",),
                ),
                raw_mime=b"raw-mime",
                provider_message_id="<msg-500@qq.com>",
                received_at=datetime(2026, 11, 15, 8, 30, tzinfo=UTC),
                attachments=(
                    ForwardedAttachment(
                        filename="notice.pdf",
                        content_type="application/pdf",
                        content=b"%PDF-1.4",
                    ),
                ),
            )

            email_id, created = await save_email(session, forwarded, bound)
            await session.commit()

            email = await session.get(Email, email_id)
            attachments = (
                await session.scalars(
                    select(EmailAttachment).where(
                        EmailAttachment.email_id == email_id
                    )
                )
            ).all()

            assert created is True
            assert email is not None
            assert email.mailbox_id == bound.mailbox_id
            assert email.provider_message_id == "<msg-500@qq.com>"
            assert email.subject == "奖学金申请"
            assert email.sender_name == "Minerva College"
            assert email.sender_address == "minerva@cuhk.edu.cn"
            assert email.recipients == ["user@example.com"]
            assert email.body_text == "请于本周五前提交材料。"
            assert email.snippet == "请于本周五前提交材料。"
            assert email.has_attachments is True
            assert email.received_at.replace(tzinfo=UTC) == datetime(
                2026, 11, 15, 8, 30, tzinfo=UTC
            )
            assert len(attachments) == 1
            assert attachments[0].filename == "notice.pdf"
            assert attachments[0].content == b"%PDF-1.4"
        await engine.dispose()

    asyncio.run(run())


def test_save_email_is_idempotent() -> None:
    """同一 (mailbox_id, provider_message_id) 重复保存只产生一条记录。"""

    async def run() -> None:
        engine, factory = await _prepare()
        async with factory() as session:
            bound = await _create_bound_user(session)
            forwarded = ForwardedMail(
                uid="501",
                forwarder_address="user@example.com",
                original=RestoredMail(
                    sender_name="Alice",
                    sender_address="alice@example.com",
                    subject="hello",
                    body_text="body",
                ),
                provider_message_id="<msg-501@qq.com>",
            )

            first_id, first_created = await save_email(session, forwarded, bound)
            await session.commit()
            second_id, second_created = await save_email(session, forwarded, bound)
            await session.commit()

            count = await session.scalar(select(func.count()).select_from(Email))

            assert first_created is True
            assert second_created is False
            assert second_id == first_id
            assert count == 1
        await engine.dispose()

    asyncio.run(run())


def test_student_ids_from_display_name() -> None:
    """显示名中的 8–10 位数字应被识别为学号。"""
    assert student_ids_from_display_name("Test User (SSE,202600000)") == (
        "202600000",
    )
    assert student_ids_from_display_name("Test User") == ()


def test_find_bound_user_by_display_ids_matches_unique_mailbox() -> None:
    """同域名内显示名学号唯一命中时应返回该绑定邮箱。"""

    async def run() -> None:
        engine, factory = await _prepare()
        async with factory() as session:
            user = User(login_email="login@example.com", display_name="Test User")
            session.add(user)
            await session.flush()
            session.add(
                Mailbox(
                    user_id=user.id,
                    provider="outlook",
                    address="test@example.com",
                    status="active",
                )
            )
            await session.commit()

            bound = await find_bound_user_by_display_ids(
                session,
                "link.cuhk.edu.cn",
                student_ids_from_display_name("Test User (SSE,202600000)"),
            )

            assert bound is not None
            assert bound.address == "test@example.com"
        await engine.dispose()

    asyncio.run(run())


def test_find_bound_user_by_display_ids_requires_same_domain() -> None:
    """学号相同但域名不同时不应命中。"""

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
                    address="202600000@example.com",
                    status="active",
                )
            )
            await session.commit()

            bound = await find_bound_user_by_display_ids(
                session, "link.cuhk.edu.cn", ("202600000",)
            )

            assert bound is None
        await engine.dispose()

    asyncio.run(run())


def test_find_bound_user_matches_learned_alias() -> None:
    """姓名地址一旦记入别名，后续可按别名精确匹配。"""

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
                    source="display_name",
                )
            )
            await session.commit()

            bound = await find_bound_user(
                session, ("alias@example.com",)
            )

            assert bound is not None
            assert bound.mailbox_id == mailbox.id
            assert bound.address == "test@example.com"
        await engine.dispose()

    asyncio.run(run())


def test_save_blacklist_entry_updates_hit_count() -> None:
    """重复写入同一地址应更新命中次数。"""

    async def run() -> None:
        engine, factory = await _prepare()
        async with factory() as session:
            await save_blacklist_entry(session, "unknown@example.com", 3)
            await save_blacklist_entry(session, "unknown@example.com", 4)
            await session.commit()

            entry = await session.scalar(
                select(EmailBlacklist).where(
                    EmailBlacklist.address == "unknown@example.com"
                )
            )
            assert entry is not None
            assert entry.hit_count == 4
        await engine.dispose()

    asyncio.run(run())


def test_save_email_ignores_inline_images_for_attachment_flag() -> None:
    """只有正文内嵌图片时，不应把邮件标记为有附件。"""

    async def run() -> None:
        engine, factory = await _prepare()
        async with factory() as session:
            bound = await _create_bound_user(session)
            forwarded = ForwardedMail(
                uid="501",
                forwarder_address="user@example.com",
                original=RestoredMail(
                    sender_name="Minerva College",
                    sender_address="minerva@cuhk.edu.cn",
                    subject="带抬头图的通知",
                    body_text="正文",
                    recipient_addresses=("user@example.com",),
                ),
                provider_message_id="<msg-501@qq.com>",
                attachments=(
                    ForwardedAttachment(
                        filename="logo.png",
                        content_type="image/png",
                        content=b"PNG1",
                        content_id="logo@example.com",
                    ),
                ),
            )

            email_id, _ = await save_email(session, forwarded, bound)
            await session.commit()

            email = await session.get(Email, email_id)
            assert email is not None
            assert email.has_attachments is False
        await engine.dispose()

    asyncio.run(run())
