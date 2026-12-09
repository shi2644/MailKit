"""绑定测试邮件识别。

测试邮件经用户邮箱转发回中心邮箱后，在这里识别测试编号并：
1. 激活待绑定邮箱（或复用已绑定的同一邮箱）；
2. 记录「外层转发地址 ↔ 绑定地址」的别名关联；
3. 把测试记录标记为成功，供小程序轮询。

只有测试邮件可以写别名关联；普通邮件不学习别名。
"""

from __future__ import annotations

import logging
import re
from dataclasses import dataclass
from datetime import UTC, datetime

from shared.contracts.status import MailboxStatus
from shared.db.models import (
    Mailbox,
    MailboxAlias,
    MailboxTestBinding,
    User,
)
from shared.mail.address import canonical_mailbox_key
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from worker.app.pipeline.parser import ForwardedMail
from worker.app.pipeline.storage import BoundUser

logger = logging.getLogger(__name__)

STATUS_PENDING = "pending"
STATUS_SUCCEEDED = "succeeded"
STATUS_EXPIRED = "expired"
STATUS_FAILED = "failed"
ALIAS_SOURCE_TEST = "test_binding"

TEST_TOKEN_RE = re.compile(r"MAILCUE-TEST-[0-9a-f]{32}")


@dataclass(frozen=True)
class TestBindingResult:
    """测试邮件的处理结果。"""

    #: 是否命中了测试邮件（命中后不再按普通邮件入库）。
    matched: bool
    user: BoundUser | None = None
    binding_id: str | None = None
    status: str | None = None


def find_test_token(forwarded: ForwardedMail) -> str | None:
    """从还原后的主题/正文或原始邮件中提取测试编号。"""
    text = f"{forwarded.original.subject}\n{forwarded.original.body_text}"
    match = TEST_TOKEN_RE.search(text)
    if match is not None:
        return match.group(0)
    match = TEST_TOKEN_RE.search(
        forwarded.raw_mime.decode("ascii", errors="ignore")
    )
    return match.group(0) if match is not None else None


def _as_utc(value: datetime) -> datetime:
    """SQLite 读出的无时区时间按 UTC 处理。"""
    return value if value.tzinfo is not None else value.replace(tzinfo=UTC)


async def handle_test_binding(
    session: AsyncSession,
    forwarded: ForwardedMail,
) -> TestBindingResult | None:
    """识别并处理绑定测试邮件；普通邮件返回 None。"""
    token = find_test_token(forwarded)
    if token is None:
        return None

    binding = await session.scalar(
        select(MailboxTestBinding).where(MailboxTestBinding.token == token)
    )
    if binding is None:
        logger.info("test_binding_unknown_token", extra={"uid": forwarded.uid})
        return TestBindingResult(matched=True, status="unknown")

    now = datetime.now(UTC)
    if binding.status == STATUS_PENDING and _as_utc(binding.expires_at) <= now:
        binding.status = STATUS_EXPIRED
        await session.commit()
        return TestBindingResult(matched=True, binding_id=binding.id, status=STATUS_EXPIRED)

    if binding.status != STATUS_PENDING:
        return TestBindingResult(
            matched=True, binding_id=binding.id, status=binding.status
        )

    user = await session.get(User, binding.user_id)
    if user is None:
        binding.status = STATUS_FAILED
        await session.commit()
        return TestBindingResult(matched=True, binding_id=binding.id, status=STATUS_FAILED)

    mailbox = await _find_or_create_mailbox(session, binding)
    if mailbox is None:
        binding.status = STATUS_FAILED
        await session.commit()
        return TestBindingResult(matched=True, binding_id=binding.id, status=STATUS_FAILED)

    forwarder = forwarded.forwarder_address.strip().lower()
    binding.status = STATUS_SUCCEEDED
    binding.succeeded_at = now
    binding.forwarder_address = forwarder or None
    if user.onboarding_state == "registered":
        user.onboarding_state = "mailbox_bound"
    await _record_alias(session, mailbox, forwarder)
    await session.commit()

    logger.info(
        "test_binding_succeeded",
        extra={
            "binding_id": binding.id,
            "mailbox_id": mailbox.id,
            "alias_learned": bool(forwarder)
            and canonical_mailbox_key(forwarder)
            != canonical_mailbox_key(mailbox.address),
        },
    )
    return TestBindingResult(
        matched=True,
        user=BoundUser(
            user_id=user.id,
            mailbox_id=mailbox.id,
            address=mailbox.address.strip().lower(),
            display_name=user.display_name,
        ),
        binding_id=binding.id,
        status=STATUS_SUCCEEDED,
    )


async def _find_or_create_mailbox(
    session: AsyncSession,
    binding: MailboxTestBinding,
) -> Mailbox | None:
    """找到同一物理邮箱的有效绑定，没有则创建。"""
    wanted = canonical_mailbox_key(binding.address)
    active_rows = list(
        await session.scalars(
            select(Mailbox).where(Mailbox.unbound_at.is_(None))
        )
    )
    for mailbox in active_rows:
        if canonical_mailbox_key(mailbox.address) != wanted:
            continue
        if mailbox.user_id == binding.user_id and mailbox.status == MailboxStatus.ACTIVE.value:
            return mailbox
        # 同一邮箱已被其他用户占用，测试失败而不是抢占。
        return None

    own = [row for row in active_rows if row.user_id == binding.user_id]
    mailbox = Mailbox(
        user_id=binding.user_id,
        provider=binding.provider,
        address=binding.address,
        canonical_address=wanted,
        auth_type="forward",
        status=MailboxStatus.ACTIVE.value,
        is_default=not own,
    )
    session.add(mailbox)
    await session.flush()
    return mailbox


async def _record_alias(
    session: AsyncSession,
    mailbox: Mailbox,
    forwarder: str,
) -> None:
    """记录测试邮件观察到的外层转发地址。"""
    normalized = forwarder.strip().lower()
    if not normalized:
        return
    if canonical_mailbox_key(normalized) == canonical_mailbox_key(mailbox.address):
        return

    entry = await session.scalar(
        select(MailboxAlias).where(MailboxAlias.address == normalized)
    )
    now = datetime.now(UTC)
    if entry is None:
        session.add(
            MailboxAlias(
                mailbox_id=mailbox.id,
                address=normalized,
                source=ALIAS_SOURCE_TEST,
                last_seen_at=now,
            )
        )
        return
    if entry.mailbox_id == mailbox.id:
        entry.source = ALIAS_SOURCE_TEST
        entry.last_seen_at = now
        return

    previous = await session.get(Mailbox, entry.mailbox_id)
    if (
        previous is None
        or previous.unbound_at is not None
        or previous.status != MailboxStatus.ACTIVE.value
    ):
        entry.mailbox_id = mailbox.id
        entry.source = ALIAS_SOURCE_TEST
        entry.last_seen_at = now
