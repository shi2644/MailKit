"""邮箱绑定测试：发送测试邮件并跟踪它经转发回到中心邮箱。

测试邮件是唯一允许学习「同一邮箱不同地址」关联的入口：
- 发起时校验地址可用性（未绑定时消耗验证码）；
- 测试邮件由 worker 识别并激活邮箱、记录别名；
- 小程序轮询状态，成功后自动完成绑定。
"""

from __future__ import annotations

import secrets
from datetime import UTC, datetime, timedelta

from shared.db.models import MailboxTestBinding, User
from shared.mail.address import canonical_mailbox_key
from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.errors import (
    ConflictError,
    DomainError,
    NotFoundError,
    ServiceUnavailableError,
)
from app.core.validation import normalize_email
from app.repositories import mailbox_repository
from app.services import auth_service, mailbox_service
from app.services.binding_test_sender import (
    BindingTestDeliveryError,
    BindingTestSender,
)

TOKEN_PREFIX = "MAILCUE-TEST-"
TEST_TTL = timedelta(minutes=15)
STATUS_PENDING = "pending"
STATUS_EXPIRED = "expired"


def _as_utc(value: datetime) -> datetime:
    """SQLite 读出的无时区时间按 UTC 处理。"""
    return value if value.tzinfo is not None else value.replace(tzinfo=UTC)


async def start_binding_test(
    session: AsyncSession,
    sender: BindingTestSender,
    user: User,
    address: str,
    provider: str,
    code: str | None,
) -> MailboxTestBinding:
    """发起一次绑定测试并发送测试邮件。

    Raises:
        DomainError: 地址已绑定、验证码缺失或地址不可用。
        ServiceUnavailableError: 测试邮件发送失败。
    """
    normalized = normalize_email(address)
    wanted = canonical_mailbox_key(normalized)
    active = await mailbox_repository.list_active(session, user.id)
    own = next(
        (
            mailbox
            for mailbox in active
            if canonical_mailbox_key(mailbox.address) == wanted
        ),
        None,
    )

    # 同一地址正在被其他用户验证时先等待，避免双方都收到测试邮件。
    other_pending = list(
        await session.scalars(
            select(MailboxTestBinding).where(
                MailboxTestBinding.address == normalized,
                MailboxTestBinding.status == STATUS_PENDING,
                MailboxTestBinding.user_id != user.id,
            )
        )
    )
    now = datetime.now(UTC)
    if any(_as_utc(row.expires_at) > now for row in other_pending):
        raise ConflictError("该邮箱正在验证中，请稍后再试")

    if own is None:
        if not code:
            raise DomainError("请先获取邮箱验证码")
        await auth_service.consume_verification_code(
            session, normalized, "bind_mailbox", code
        )
        await mailbox_service.ensure_mailbox_available(session, normalized)

    # 同一地址只保留最新一次测试。
    await session.execute(
        update(MailboxTestBinding)
        .where(
            MailboxTestBinding.user_id == user.id,
            MailboxTestBinding.address == normalized,
            MailboxTestBinding.status == STATUS_PENDING,
        )
        .values(status=STATUS_EXPIRED)
    )

    token = f"{TOKEN_PREFIX}{secrets.token_hex(16)}"
    binding = MailboxTestBinding(
        user_id=user.id,
        address=normalized,
        provider=provider.strip().lower() or "qq",
        token=token,
        status=STATUS_PENDING,
        expires_at=now + TEST_TTL,
    )
    session.add(binding)
    await session.flush()

    try:
        await sender.send_test(normalized, token)
    except BindingTestDeliveryError as exc:
        raise ServiceUnavailableError("测试邮件发送失败，请稍后重试") from exc

    await session.commit()
    await session.refresh(binding)
    return binding


async def get_binding_test(
    session: AsyncSession,
    user: User,
    test_id: str,
) -> MailboxTestBinding:
    """读取绑定测试状态；过期的 pending 会标记为 expired。"""
    binding = await session.scalar(
        select(MailboxTestBinding).where(
            MailboxTestBinding.id == test_id,
            MailboxTestBinding.user_id == user.id,
        )
    )
    if binding is None:
        raise NotFoundError("测试记录不存在")

    if (
        binding.status == STATUS_PENDING
        and _as_utc(binding.expires_at) <= datetime.now(UTC)
    ):
        binding.status = STATUS_EXPIRED
        await session.commit()
        await session.refresh(binding)
    return binding
