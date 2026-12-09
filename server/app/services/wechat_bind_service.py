"""服务号 openid 与小程序用户的绑定码。"""

from __future__ import annotations

import hashlib
import hmac
import secrets
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta

from shared.db.models import (
    AgentFailure,
    AgentIssueReport,
    ChatSession,
    ChatTrace,
    EmailFeedback,
    Notification,
    ProfileChange,
    ProfileFact,
    ProfileTopic,
    User,
    UserProfile,
    WeChatBindCode,
)
from sqlalchemy import delete, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.core.errors import ConflictError, RateLimitError, UnauthorizedError
from app.repositories import user_repository

CODE_TTL_SECONDS = 10 * 60
MAX_ATTEMPTS = 5


@dataclass(frozen=True)
class BindResult:
    """绑定结果。"""

    mp_openid: str
    rebound: bool


def _secret() -> str:
    return settings.auth_secret_key.get_secret_value() or "mailkit-bind-code"


def _hash_code(code: str) -> str:
    return hmac.new(
        _secret().encode("utf-8"),
        code.encode("utf-8"),
        hashlib.sha256,
    ).hexdigest()


async def issue_code(
    session: AsyncSession,
    mp_openid: str,
) -> tuple[str, int]:
    """为服务号 openid 生成一次性绑定码；旧码立即失效。"""
    now = datetime.now(UTC)
    await session.execute(
        update(WeChatBindCode)
        .where(
            WeChatBindCode.mp_openid == mp_openid,
            WeChatBindCode.consumed_at.is_(None),
        )
        .values(consumed_at=now)
    )

    for _ in range(5):
        code = f"{secrets.randbelow(1_000_000):06d}"
        code_hash = _hash_code(code)
        exists = await session.scalar(
            select(WeChatBindCode.id).where(WeChatBindCode.code_hash == code_hash)
        )
        if exists is not None:
            continue
        session.add(
            WeChatBindCode(
                code_hash=code_hash,
                mp_openid=mp_openid,
                expires_at=now + timedelta(seconds=CODE_TTL_SECONDS),
            )
        )
        await session.flush()
        return code, CODE_TTL_SECONDS

    raise RateLimitError("绑定码生成失败，请稍后再试")


async def _has_account_data(session: AsyncSession, user_id: str) -> bool:
    """账号是否已有聊天记录或有效画像。"""
    chat = await session.scalar(
        select(ChatSession.id).where(ChatSession.user_id == user_id).limit(1)
    )
    if chat is not None:
        return True
    fact = await session.scalar(
        select(ProfileFact.id).where(ProfileFact.user_id == user_id).limit(1)
    )
    if fact is not None:
        return True
    topic = await session.scalar(
        select(ProfileTopic.id).where(ProfileTopic.user_id == user_id).limit(1)
    )
    if topic is not None:
        return True
    profile = await session.get(UserProfile, user_id)
    if profile is None:
        return False
    extras = profile.extras or {}
    return bool(
        (profile.identity_type not in {"", "other"})
        or profile.stage
        or profile.major
        or profile.work_content
        or profile.mbti
        or profile.research_directions
        or profile.personality
        or profile.wants
        or profile.interests
        or profile.rhythms
        or extras.get("answered_slots")
    )


async def _merge_guest_data(
    session: AsyncSession,
    guest: User,
    user: User,
) -> None:
    """把访客聊天和画像迁到刚绑定的干净账号。"""
    for model in (
        ChatSession,
        ChatTrace,
        ProfileFact,
        ProfileTopic,
        ProfileChange,
        Notification,
        AgentIssueReport,
        AgentFailure,
        EmailFeedback,
    ):
        await session.execute(
            update(model)
            .where(model.user_id == guest.id)
            .values(user_id=user.id)
        )
    guest_profile = await session.get(UserProfile, guest.id)
    if guest_profile is not None:
        target_profile = await session.get(UserProfile, user.id)
        if target_profile is None:
            target_profile = UserProfile(user_id=user.id)
            session.add(target_profile)
        for column in UserProfile.__table__.columns:
            if column.name in {"user_id", "created_at"}:
                continue
            setattr(target_profile, column.name, getattr(guest_profile, column.name))
        await session.delete(guest_profile)
    await session.execute(delete(User).where(User.id == guest.id))
    await session.flush()


async def bind(
    session: AsyncSession,
    user: User,
    code: str,
) -> BindResult:
    """消费绑定码，把服务号 openid 绑到当前小程序用户。"""
    now = datetime.now(UTC)
    record = await session.scalar(
        select(WeChatBindCode).where(
            WeChatBindCode.code_hash == _hash_code(code),
            WeChatBindCode.consumed_at.is_(None),
        )
    )
    if record is None:
        raise UnauthorizedError("绑定码无效或已使用")

    expires_at = record.expires_at
    if expires_at.tzinfo is None:
        expires_at = expires_at.replace(tzinfo=UTC)
    if expires_at <= now:
        record.consumed_at = now
        await session.commit()
        raise UnauthorizedError("绑定码已过期，请在服务号重新获取")

    if record.attempts >= MAX_ATTEMPTS:
        raise RateLimitError("绑定码错误次数过多，请重新获取")

    other = await user_repository.get_user_by_mp_openid(session, record.mp_openid)
    if other is not None and other.id == user.id:
        record.consumed_at = now
        await session.commit()
        return BindResult(mp_openid=record.mp_openid, rebound=False)

    if await _has_account_data(session, user.id):
        raise ConflictError(
            "当前账号已经有聊天记录或用户画像，不能绑定服务号。"
            "可以继续以访客身份使用服务号，或使用一个没有数据的新账号绑定。"
        )

    rebound = other is not None and other.id != user.id
    if rebound and other is not None:
        if other.login_email is None:
            await _merge_guest_data(session, other, user)
        else:
            other.wechat_mp_openid = None
            await session.flush()

    user.wechat_mp_openid = record.mp_openid
    record.consumed_at = now
    await session.commit()
    return BindResult(mp_openid=record.mp_openid, rebound=rebound)


async def unbind(session: AsyncSession, user: User) -> bool:
    """解除当前用户与服务号的绑定，并作废该 openid 的未使用绑定码。"""
    mp_openid = user.wechat_mp_openid
    if not mp_openid:
        return False
    await session.execute(
        update(WeChatBindCode)
        .where(
            WeChatBindCode.mp_openid == mp_openid,
            WeChatBindCode.consumed_at.is_(None),
        )
        .values(consumed_at=datetime.now(UTC))
    )
    user.wechat_mp_openid = None
    await session.commit()
    return True
