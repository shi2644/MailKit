"""单封邮件相关的数据库读写。

- 按收件人地址查找已绑定用户；
- 保存未绑定用户的邮件原文，供后续分析；
- 写入或更新黑名单记录。

只做持久化，不写业务规则；事务由调用方（processor）控制。
"""

from __future__ import annotations

import hashlib
import re
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import UTC, datetime

from shared.contracts.status import EmailStatus, MailboxStatus
from shared.db.models import (
    Email,
    EmailAttachment,
    EmailBlacklist,
    Mailbox,
    MailboxAlias,
    UnboundEmail,
    User,
)
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from worker.app.pipeline.parser import ForwardedMail

BLACKLIST_REASON_UNBOUND_RECIPIENT = "unbound_recipient"
SNIPPET_LENGTH = 200
ALIAS_STATUS_ACTIVE = "active"
STUDENT_ID_RE = re.compile(r"(?<!\d)(\d{8,10})(?!\d)")


@dataclass(frozen=True)
class BoundUser:
    """匹配到绑定邮箱的用户信息。"""

    user_id: str
    mailbox_id: str
    address: str
    display_name: str | None


async def find_bound_user(
    session: AsyncSession,
    addresses: Sequence[str],
) -> BoundUser | None:
    """按地址查找已绑定的用户，先匹配绑定地址，再匹配别名。

    别名在这里是**只读**的：普通邮件可以命中已有关联完成归属，
    但没有任何写入入口；新关联只能由绑定测试邮件创建。

    只认未解绑（`unbound_at` 为空）且状态为 active 的邮箱；
    多个地址命中多个用户时，返回最早绑定的一条。

    Args:
        session: 数据库会话。
        addresses: 地址列表，大小写不敏感。

    Returns:
        绑定用户信息；没有命中时返回 None。
    """
    normalized = sorted(
        {address.strip().lower() for address in addresses if address.strip()}
    )
    if not normalized:
        return None

    canonical = (
        await session.execute(
            _bound_mailbox_query()
            .where(func.lower(Mailbox.address).in_(normalized))
            .limit(1)
        )
    ).first()
    if canonical is not None:
        return _bound_user(canonical)

    alias = (
        await session.execute(
            _bound_mailbox_query()
            .join(MailboxAlias, MailboxAlias.mailbox_id == Mailbox.id)
            .where(
                func.lower(MailboxAlias.address).in_(normalized),
                MailboxAlias.status == ALIAS_STATUS_ACTIVE,
            )
            .limit(1)
        )
    ).first()
    return _bound_user(alias) if alias is not None else None


def _bound_mailbox_query():
    """构造「用户 + 有效绑定邮箱」的基础查询。"""
    return (
        select(Mailbox.user_id, Mailbox.id, Mailbox.address, User.display_name)
        .join(User, User.id == Mailbox.user_id)
        .where(
            Mailbox.unbound_at.is_(None),
            Mailbox.status == MailboxStatus.ACTIVE.value,
        )
        .order_by(Mailbox.created_at.asc())
    )


def _bound_user(row) -> BoundUser:
    """把查询行转换为 BoundUser。"""
    user_id, mailbox_id, address, display_name = row
    return BoundUser(
        user_id=user_id,
        mailbox_id=mailbox_id,
        address=address.strip().lower(),
        display_name=display_name,
    )


def student_ids_from_display_name(display_name: str | None) -> tuple[str, ...]:
    """从显示名中提取 8–10 位数字（CUHK 显示名里的学号）。

    例如 `Haoyu Shi (SSE,202600000)` → `("202600000",)`。
    """
    if not display_name:
        return ()
    return tuple(dict.fromkeys(STUDENT_ID_RE.findall(display_name)))


async def find_bound_user_by_display_ids(
    session: AsyncSession,
    domain: str,
    student_ids: Sequence[str],
) -> BoundUser | None:
    """按「同域名 + 显示名学号」查找唯一的绑定用户。

    只在同一域名内比较；必须恰好命中一个邮箱，避免多用户同校时误判。

    Args:
        session: 数据库会话。
        domain: 外层发件人的域名，例如 `link.cuhk.edu.cn`。
        student_ids: 从显示名提取出的数字标识。

    Returns:
        唯一命中的绑定用户；没有命中或命中多个时返回 None。
    """
    wanted = {value for value in student_ids if value}
    domain = domain.strip().lower()
    if not wanted or not domain:
        return None

    pattern = f"%@{_escape_like(domain)}"
    rows = (
        await session.execute(
            _bound_mailbox_query().where(
                func.lower(Mailbox.address).like(pattern, escape="\\")
            )
        )
    ).all()
    matches = [
        row
        for row in rows
        if row.address.strip().lower().split("@", 1)[0] in wanted
    ]
    if len(matches) != 1:
        return None
    return _bound_user(matches[0])


def _escape_like(value: str) -> str:
    """转义 LIKE 模式中的通配符。"""
    return (
        value.replace("\\", "\\\\")
        .replace("%", "\\%")
        .replace("_", "\\_")
    )


async def save_email(
    session: AsyncSession,
    forwarded: ForwardedMail,
    bound: BoundUser,
) -> tuple[str, bool]:
    """把命中用户的完整邮件写入 `emails`（含附件）。

    幂等键为 `(mailbox_id, provider_message_id)`：队列重复投递时返回已有
    邮件 ID，不重复插入、不重复写附件。

    Args:
        session: 数据库会话；事务由调用方提交。
        forwarded: 第一层处理结果，包含还原后的正文与附件。
        bound: 命中的绑定用户及邮箱。

    Returns:
        `(emails.id, 是否新建)`。
    """
    provider_message_id = (
        forwarded.provider_message_id.strip() or f"uid:{forwarded.uid}"
    )[:255]
    existing = await session.scalar(
        select(Email.id).where(
            Email.mailbox_id == bound.mailbox_id,
            Email.provider_message_id == provider_message_id,
        )
    )
    if existing is not None:
        return existing, False

    original = forwarded.original
    received_at = forwarded.received_at or datetime.now(UTC)
    email = Email(
        mailbox_id=bound.mailbox_id,
        provider_message_id=provider_message_id,
        subject=original.subject[:500],
        sender_name=(original.sender_name or None),
        sender_address=(original.sender_address or "")[:254],
        recipients=list(original.recipient_addresses),
        snippet=_snippet(original.body_text),
        received_at=received_at,
        status=EmailStatus.RECEIVED.value,
        has_attachments=any(
            attachment.content_id is None for attachment in forwarded.attachments
        ),
        body_text=original.body_text,
        body_html=forwarded.body_html,
        fingerprint=_fingerprint(forwarded, received_at),
    )
    session.add(email)
    await session.flush()

    for attachment in forwarded.attachments:
        session.add(
            EmailAttachment(
                email_id=email.id,
                filename=attachment.filename[:255],
                content_type=attachment.content_type[:100],
                content_id=attachment.content_id,
                size_bytes=len(attachment.content),
                content=attachment.content,
            )
        )
    return email.id, True


def _snippet(body_text: str) -> str:
    """取正文前若干字符作为列表摘要。"""
    compact = " ".join(body_text.split())
    return compact[:SNIPPET_LENGTH]


def _fingerprint(forwarded: ForwardedMail, received_at: datetime) -> str:
    """生成用于重复邮件排查的指纹；不包含正文。"""
    original = forwarded.original
    seed = "\n".join(
        (
            original.sender_address or "",
            original.subject,
            received_at.isoformat(),
        )
    )
    return hashlib.sha256(seed.encode("utf-8")).hexdigest()


async def save_unbound_email(
    session: AsyncSession,
    forwarded: ForwardedMail,
    address: str,
) -> None:
    """保存一封未绑定用户的邮件。

    同一 `(uid, address)` 只保存一次，保证队列重复投递时幂等。

    Args:
        session: 数据库会话。
        forwarded: 第一层处理结果，包含原始 MIME。
        address: 未绑定的收件人地址。
    """
    normalized = address.strip().lower()
    exists = await session.scalar(
        select(UnboundEmail.id).where(
            UnboundEmail.uid == forwarded.uid,
            UnboundEmail.address == normalized,
        )
    )
    if exists is not None:
        return

    original = forwarded.original
    session.add(
        UnboundEmail(
            address=normalized,
            sender_name=original.sender_name,
            sender_address=original.sender_address,
            subject=original.subject,
            body_text=original.body_text,
            raw_mime=forwarded.raw_mime,
            uid=forwarded.uid,
        )
    )


async def save_blacklist_entry(
    session: AsyncSession,
    address: str,
    hit_count: int,
) -> None:
    """写入或更新一条黑名单记录。

    Args:
        session: 数据库会话。
        address: 被拉黑的邮箱地址。
        hit_count: 触发黑名单时的窗口内命中次数。
    """
    normalized = address.strip().lower()
    entry = await session.scalar(
        select(EmailBlacklist).where(EmailBlacklist.address == normalized)
    )
    if entry is None:
        session.add(
            EmailBlacklist(
                address=normalized,
                reason=BLACKLIST_REASON_UNBOUND_RECIPIENT,
                hit_count=hit_count,
            )
        )
        return

    entry.hit_count = max(entry.hit_count, hit_count)
