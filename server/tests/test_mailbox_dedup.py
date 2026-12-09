"""邮箱重复绑定校验测试：规范化地址与已学习别名。"""

from __future__ import annotations

import asyncio
from datetime import UTC, datetime

import pytest
from shared.db.models import Base, Mailbox, MailboxAlias, User
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from app.core.errors import ConflictError
from app.core.validation import canonical_mailbox_key
from app.services.mailbox_service import ensure_mailbox_available

SCHOOL_ID_ADDRESS = "test@example.com"
SCHOOL_NAME_ADDRESS = "alias@example.com"


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("User@Example.com", "user@example.com"),
        ("first.last@gmail.com", "firstlast@gmail.com"),
        ("first.last+tag@gmail.com", "firstlast@gmail.com"),
        ("123456@foxmail.com", "123456@qq.com"),
        ("123456@qq.com", "123456@qq.com"),
        ("user+news@outlook.com", "user@outlook.com"),
    ],
)
def test_canonical_mailbox_key(raw: str, expected: str) -> None:
    """不同写法的同一邮箱应归一到同一个键。"""
    assert canonical_mailbox_key(raw) == expected


async def _prepare():
    """创建只包含用户、邮箱与别名的最小数据库。"""
    engine = create_async_engine("sqlite+aiosqlite:///:memory:")
    async with engine.begin() as connection:
        await connection.run_sync(
            Base.metadata.create_all,
            tables=[User.__table__, Mailbox.__table__, MailboxAlias.__table__],
        )
    return engine, async_sessionmaker(engine, expire_on_commit=False)


def test_name_address_rejected_when_student_id_mailbox_active() -> None:
    """同一收件箱的姓名地址不能绕过学号地址再次绑定。"""

    async def run() -> None:
        engine, factory = await _prepare()
        async with factory() as session:
            user = User(login_email="owner@example.com")
            session.add(user)
            await session.flush()
            mailbox = Mailbox(
                user_id=user.id,
                provider="outlook",
                address=SCHOOL_ID_ADDRESS,
                canonical_address=SCHOOL_ID_ADDRESS,
                status="active",
            )
            session.add(mailbox)
            await session.flush()
            session.add(
                MailboxAlias(
                    mailbox_id=mailbox.id,
                    address=SCHOOL_NAME_ADDRESS,
                    source="display_name",
                )
            )
            await session.commit()

            with pytest.raises(ConflictError):
                await ensure_mailbox_available(session, SCHOOL_NAME_ADDRESS)
        await engine.dispose()

    asyncio.run(run())


def test_alias_of_paused_mailbox_still_blocks_rebind() -> None:
    """别名挂在已解绑的旧记录上，只要同一地址仍有有效绑定，也必须拒绝。"""

    async def run() -> None:
        engine, factory = await _prepare()
        async with factory() as session:
            user = User(login_email="owner@example.com")
            session.add(user)
            await session.flush()
            old = Mailbox(
                user_id=user.id,
                provider="outlook",
                address=SCHOOL_ID_ADDRESS,
                status="paused",
                unbound_at=datetime(2026, 11, 17, tzinfo=UTC),
            )
            session.add(old)
            await session.flush()
            session.add(
                MailboxAlias(
                    mailbox_id=old.id,
                    address=SCHOOL_NAME_ADDRESS,
                    source="display_name",
                )
            )
            session.add(
                Mailbox(
                    user_id=user.id,
                    provider="outlook",
                    address=SCHOOL_ID_ADDRESS,
                    canonical_address=SCHOOL_ID_ADDRESS,
                    status="active",
                )
            )
            await session.commit()

            with pytest.raises(ConflictError):
                await ensure_mailbox_available(session, SCHOOL_NAME_ADDRESS)
        await engine.dispose()

    asyncio.run(run())


def test_rebind_allowed_when_no_active_mailbox() -> None:
    """没有任何有效绑定时，历史别名不应阻止重新绑定。"""

    async def run() -> None:
        engine, factory = await _prepare()
        async with factory() as session:
            user = User(login_email="owner@example.com")
            session.add(user)
            await session.flush()
            old = Mailbox(
                user_id=user.id,
                provider="outlook",
                address=SCHOOL_ID_ADDRESS,
                status="paused",
                unbound_at=datetime(2026, 11, 17, tzinfo=UTC),
            )
            session.add(old)
            await session.flush()
            session.add(
                MailboxAlias(
                    mailbox_id=old.id,
                    address=SCHOOL_NAME_ADDRESS,
                    source="display_name",
                )
            )
            await session.commit()

            await ensure_mailbox_available(session, SCHOOL_NAME_ADDRESS)
        await engine.dispose()

    asyncio.run(run())
