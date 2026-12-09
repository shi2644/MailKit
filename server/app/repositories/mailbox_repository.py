"""用户邮箱数据库读写。"""

from __future__ import annotations

from shared.contracts.status import MailboxStatus
from shared.db.models import Mailbox, MailboxAlias
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession


async def list_active(
    session: AsyncSession,
    user_id: str,
) -> list[Mailbox]:
    """列出用户未解绑的邮箱。"""
    result = await session.scalars(
        select(Mailbox)
        .where(
            Mailbox.user_id == user_id,
            Mailbox.unbound_at.is_(None),
            Mailbox.status == MailboxStatus.ACTIVE.value,
        )
        .order_by(Mailbox.created_at.asc())
    )
    return list(result)


async def list_all(session: AsyncSession) -> list[Mailbox]:
    """列出所有邮箱（含已解绑），用于绑定查重时还原别名关系。"""
    result = await session.scalars(
        select(Mailbox).order_by(Mailbox.created_at.asc())
    )
    return list(result)


async def list_all_aliases(session: AsyncSession) -> list[MailboxAlias]:
    """列出所有已学习的邮箱别名。"""
    result = await session.scalars(
        select(MailboxAlias).order_by(MailboxAlias.created_at.asc())
    )
    return list(result)


async def count_active(session: AsyncSession, user_id: str) -> int:
    """统计用户未解绑邮箱数量。"""
    count = await session.scalar(
        select(func.count())
        .select_from(Mailbox)
        .where(
            Mailbox.user_id == user_id,
            Mailbox.unbound_at.is_(None),
        )
    )
    return int(count or 0)


async def get_owned_active(
    session: AsyncSession,
    mailbox_id: str,
    user_id: str,
) -> Mailbox | None:
    """查询属于指定用户且未解绑的邮箱。"""
    return await session.scalar(
        select(Mailbox).where(
            Mailbox.id == mailbox_id,
            Mailbox.user_id == user_id,
            Mailbox.unbound_at.is_(None),
        )
    )


async def create_mailbox(
    session: AsyncSession,
    user_id: str,
    address: str,
    canonical_address: str,
    provider: str,
    is_default: bool,
) -> Mailbox:
    """创建转发方式绑定的邮箱。"""
    mailbox = Mailbox(
        user_id=user_id,
        provider=provider,
        address=address,
        canonical_address=canonical_address,
        auth_type="forward",
        status=MailboxStatus.ACTIVE.value,
        is_default=is_default,
    )
    session.add(mailbox)
    await session.flush()
    return mailbox
