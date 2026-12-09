"""邮箱绑定业务规则。"""

from __future__ import annotations

from datetime import UTC, datetime

from shared.contracts.status import MailboxStatus
from shared.db.models import Mailbox, User
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.errors import ConflictError, NotFoundError
from app.core.validation import canonical_mailbox_key
from app.repositories import mailbox_repository
from app.services import auth_service
from app.services.code_sender import VerificationCodeSender


async def ensure_mailbox_available(
    session: AsyncSession,
    address: str,
) -> None:
    """确保同一物理邮箱没有被任何用户绑定。

    先把所有历史邮箱地址与已学习别名归并成「同一收件箱」集合，
    再判断待绑定地址是否与某个有效绑定落在同一集合：
    `test@example.com` 与 `alias@example.com`
    因此不能被当成两个邮箱重复绑定。

    Raises:
        ConflictError: 地址或其别名已被有效绑定。
    """
    wanted = canonical_mailbox_key(address)
    mailboxes = await mailbox_repository.list_all(session)
    aliases = await mailbox_repository.list_all_aliases(session)

    parent: dict[str, str] = {}

    def find(key: str) -> str:
        parent.setdefault(key, key)
        while parent[key] != key:
            parent[key] = parent[parent[key]]
            key = parent[key]
        return key

    def union(left: str, right: str) -> None:
        left_root, right_root = find(left), find(right)
        if left_root != right_root:
            parent[right_root] = left_root

    owner_keys: dict[str, str] = {}
    for mailbox in mailboxes:
        key = canonical_mailbox_key(mailbox.address)
        owner_keys[mailbox.id] = key
        find(key)
    for alias in aliases:
        owner = owner_keys.get(alias.mailbox_id)
        if owner is not None:
            union(owner, canonical_mailbox_key(alias.address))

    wanted_root = find(wanted)
    for mailbox in mailboxes:
        if mailbox.unbound_at is not None:
            continue
        if find(canonical_mailbox_key(mailbox.address)) == wanted_root:
            raise ConflictError("该邮箱已绑定")


async def request_bind_code(
    session: AsyncSession,
    sender: VerificationCodeSender,
    address: str,
) -> None:
    """向待绑定邮箱发送验证码。

    Args:
        session: 数据库会话。
        sender: 验证码发送器。
        address: 已归一化的邮箱地址。

    Raises:
        ConflictError: 地址已被任意用户绑定。
    """
    await ensure_mailbox_available(session, address)

    await auth_service.issue_verification_code(
        session, sender, address, "bind_mailbox"
    )


async def bind_mailbox(
    session: AsyncSession,
    user: User,
    address: str,
    provider: str,
    code: str,
) -> Mailbox:
    """校验验证码后绑定一个转发邮箱。

    Args:
        session: 数据库会话。
        user: 当前用户。
        address: 已归一化的邮箱地址。
        provider: qq / 163 / gmail / outlook 等。
        code: 6 位验证码。

    Raises:
        ConflictError: 地址已被绑定。
        UnauthorizedError: 验证码无效。
    """
    await auth_service.consume_verification_code(
        session, address, "bind_mailbox", code
    )

    await ensure_mailbox_available(session, address)

    count = await mailbox_repository.count_active(session, user.id)
    mailbox = await mailbox_repository.create_mailbox(
        session,
        user.id,
        address,
        canonical_mailbox_key(address),
        provider,
        is_default=count == 0,
    )

    if user.onboarding_state == "registered":
        user.onboarding_state = "mailbox_bound"

    await session.commit()
    return mailbox


async def list_mailboxes(
    session: AsyncSession,
    user: User,
) -> list[Mailbox]:
    """列出当前用户未解绑的邮箱。"""
    return await mailbox_repository.list_active(session, user.id)


async def unbind_mailbox(
    session: AsyncSession,
    user: User,
    mailbox_id: str,
) -> None:
    """软解绑邮箱。

    Raises:
        NotFoundError: 邮箱不存在、不属于当前用户或已解绑。
    """
    mailbox = await mailbox_repository.get_owned_active(
        session, mailbox_id, user.id
    )
    if mailbox is None:
        raise NotFoundError("邮箱不存在或已解绑")

    mailbox.unbound_at = datetime.now(UTC)
    mailbox.status = MailboxStatus.PAUSED.value
    await session.commit()
