"""注册、登录与令牌业务规则。"""

from __future__ import annotations

import secrets
from datetime import UTC, datetime, timedelta

from shared.db.models import AuthSession, User
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.core.errors import (
    ConflictError,
    NotFoundError,
    RateLimitError,
    ServiceUnavailableError,
    UnauthorizedError,
)
from app.core.security import (
    create_access_token,
    decode_access_token,
    generate_refresh_token,
    hash_refresh_token,
    hash_verification_code,
    verify_verification_code,
)
from app.repositories import (
    auth_session_repository,
    user_repository,
    verification_code_repository,
)
from app.schemas.auth import TokenResponse, UserResponse
from app.services.code_sender import CodeDeliveryError, VerificationCodeSender

_SESSION_ACTIVE = "active"
_SESSION_REVOKED = "revoked"


def _as_utc(value: datetime) -> datetime:
    """把 SQLite 返回的无时区时间按 UTC 处理。"""
    return value if value.tzinfo is not None else value.replace(tzinfo=UTC)


def _user_response(user: User) -> UserResponse:
    """把用户模型转成响应结构。"""
    return UserResponse(
        id=user.id,
        login_email=user.login_email,
        display_name=user.display_name,
        onboarding_state=user.onboarding_state,
    )


def _is_session_valid(auth_session: AuthSession | None) -> bool:
    """判断登录会话是否仍可使用。"""
    if (
        auth_session is None
        or auth_session.status != _SESSION_ACTIVE
        or auth_session.revoked_at is not None
    ):
        return False
    return _as_utc(auth_session.expires_at) > datetime.now(UTC)


async def request_auth_code(
    session: AsyncSession,
    sender: VerificationCodeSender,
    email: str,
    purpose: str,
) -> None:
    """请求注册或登录验证码。

    Args:
        session: 数据库会话。
        sender: 验证码发送器。
        email: 已归一化的邮箱。
        purpose: register 或 login。

    Raises:
        ConflictError: 注册邮箱已存在。
        NotFoundError: 登录邮箱不存在。
        RateLimitError: 发送过于频繁。
        ServiceUnavailableError: 邮件发送失败。
    """
    user = await user_repository.get_user_by_email(session, email)
    if purpose == "register" and user is not None:
        raise ConflictError("该邮箱已注册，请直接登录")
    if purpose == "login" and user is None:
        raise NotFoundError("该邮箱尚未注册")

    await issue_verification_code(session, sender, email, purpose)


async def issue_verification_code(
    session: AsyncSession,
    sender: VerificationCodeSender,
    email: str,
    purpose: str,
) -> None:
    """生成并发送验证码；只做频率限制与投递。

    Args:
        session: 数据库会话。
        sender: 验证码发送器。
        email: 已归一化的邮箱。
        purpose: register / login / bind_mailbox。

    Raises:
        RateLimitError: 发送过于频繁或超过每小时上限。
        ServiceUnavailableError: 邮件发送失败。
    """
    now = datetime.now(UTC)
    latest = await verification_code_repository.latest_code(session, email, purpose)
    if latest is not None:
        elapsed = (now - _as_utc(latest.created_at)).total_seconds()
        if elapsed < settings.verification_code_resend_seconds:
            raise RateLimitError("验证码发送过于频繁，请稍后再试")

    count = await verification_code_repository.count_codes_since(
        session,
        email,
        purpose,
        now - timedelta(hours=1),
    )
    if count >= settings.verification_code_hourly_limit:
        raise RateLimitError("验证码发送次数已达上限，请稍后再试")

    code = f"{secrets.randbelow(1_000_000):06d}"
    try:
        await sender.send_code(email, code, purpose)
    except CodeDeliveryError as exc:
        raise ServiceUnavailableError("验证码邮件发送失败，请稍后重试") from exc

    await verification_code_repository.create_code(
        session,
        email,
        purpose,
        hash_verification_code(code),
        now + timedelta(seconds=settings.verification_code_ttl_seconds),
    )
    await session.commit()


async def consume_verification_code(
    session: AsyncSession,
    email: str,
    purpose: str,
    code: str,
) -> None:
    """校验并消费验证码。

    校验成功后只标记 `consumed_at`，由调用方的业务事务统一提交。

    Args:
        session: 数据库会话。
        email: 已归一化的邮箱。
        purpose: register / login / bind_mailbox。
        code: 用户提交的 6 位验证码。

    Raises:
        UnauthorizedError: 验证码不存在、过期或错误。
        RateLimitError: 错误次数过多。
    """
    record = await verification_code_repository.latest_pending_code(
        session, email, purpose
    )
    if record is None:
        raise UnauthorizedError("验证码无效或已过期，请重新获取")

    now = datetime.now(UTC)
    if _as_utc(record.expires_at) <= now:
        raise UnauthorizedError("验证码已过期，请重新获取")

    if record.attempts >= settings.verification_code_max_attempts:
        raise RateLimitError("验证码错误次数过多，请重新获取")

    if not verify_verification_code(code, record.code_hash):
        record.attempts += 1
        await session.commit()
        raise UnauthorizedError("验证码错误")

    record.consumed_at = now


async def register(
    session: AsyncSession,
    email: str,
    code: str,
    display_name: str | None,
) -> TokenResponse:
    """邮箱验证码注册并签发令牌。"""
    await consume_verification_code(session, email, "register", code)

    existing = await user_repository.get_user_by_email(session, email)
    if existing is not None:
        raise ConflictError("该邮箱已注册，请直接登录")

    user = await user_repository.create_user(session, email, display_name)
    tokens = await _issue_tokens(session, user)
    await session.commit()
    return tokens


async def login(
    session: AsyncSession,
    email: str,
    code: str,
) -> TokenResponse:
    """邮箱验证码登录并签发令牌。"""
    await consume_verification_code(session, email, "login", code)

    user = await user_repository.get_user_by_email(session, email)
    if user is None or user.status != "active":
        raise UnauthorizedError("账号不可用，请联系管理员")

    tokens = await _issue_tokens(session, user)
    await session.commit()
    return tokens


async def issue_tokens_for_user(
    session: AsyncSession,
    user: User,
) -> TokenResponse:
    """为已确认身份的用户签发令牌；由调用方负责提交事务。"""
    return await _issue_tokens(session, user)


async def _issue_tokens(
    session: AsyncSession,
    user: User,
) -> TokenResponse:
    """创建登录会话并生成访问/刷新令牌。"""
    refresh_token = generate_refresh_token()
    auth_session = await auth_session_repository.create_auth_session(
        session,
        user.id,
        hash_refresh_token(refresh_token),
        datetime.now(UTC) + timedelta(seconds=settings.refresh_token_ttl_seconds),
    )
    try:
        access_token = create_access_token(user.id, auth_session.id)
    except RuntimeError as exc:
        raise ServiceUnavailableError("认证服务未配置") from exc

    return TokenResponse(
        access_token=access_token,
        refresh_token=refresh_token,
        expires_in=settings.access_token_ttl_seconds,
        user=_user_response(user),
    )


async def refresh_tokens(
    session: AsyncSession,
    refresh_token: str,
) -> TokenResponse:
    """轮换 refresh token 并签发新的访问令牌。

    Raises:
        UnauthorizedError: 刷新令牌无效、已撤销或已过期。
    """
    auth_session = await auth_session_repository.get_session_by_refresh_hash(
        session,
        hash_refresh_token(refresh_token),
    )
    if not _is_session_valid(auth_session):
        raise UnauthorizedError("登录已失效，请重新登录")

    user = await user_repository.get_user_by_id(session, auth_session.user_id)
    if user is None or user.status != "active":
        raise UnauthorizedError("账号不可用，请联系管理员")

    new_refresh = generate_refresh_token()
    now = datetime.now(UTC)
    auth_session.refresh_token_hash = hash_refresh_token(new_refresh)
    auth_session.expires_at = now + timedelta(
        seconds=settings.refresh_token_ttl_seconds
    )
    auth_session.last_used_at = now

    try:
        access_token = create_access_token(user.id, auth_session.id)
    except RuntimeError as exc:
        raise ServiceUnavailableError("认证服务未配置") from exc

    await session.commit()
    return TokenResponse(
        access_token=access_token,
        refresh_token=new_refresh,
        expires_in=settings.access_token_ttl_seconds,
        user=_user_response(user),
    )


async def logout(session: AsyncSession, refresh_token: str) -> None:
    """撤销刷新令牌对应的会话；令牌不存在时静默成功。"""
    auth_session = await auth_session_repository.get_session_by_refresh_hash(
        session,
        hash_refresh_token(refresh_token),
    )
    if auth_session is None or auth_session.status != _SESSION_ACTIVE:
        return

    auth_session.status = _SESSION_REVOKED
    auth_session.revoked_at = datetime.now(UTC)
    await session.commit()


async def get_user_by_access_token(
    session: AsyncSession,
    token: str,
) -> User:
    """根据访问令牌返回当前用户。

    Raises:
        UnauthorizedError: 令牌无效、会话失效或用户不可用。
        ServiceUnavailableError: AUTH_SECRET_KEY 未配置。
    """
    try:
        payload = decode_access_token(token)
    except RuntimeError as exc:
        raise ServiceUnavailableError("认证服务未配置") from exc
    except ValueError as exc:
        raise UnauthorizedError("登录已失效，请重新登录") from exc

    session_id = str(payload.get("sid") or "")
    user_id = str(payload.get("sub") or "")
    if not session_id or not user_id:
        raise UnauthorizedError("登录已失效，请重新登录")

    auth_session = await auth_session_repository.get_session_by_id(
        session, session_id
    )
    if (
        auth_session is None
        or auth_session.user_id != user_id
        or not _is_session_valid(auth_session)
    ):
        raise UnauthorizedError("登录已失效，请重新登录")

    user = await user_repository.get_user_by_id(session, user_id)
    if user is None or user.status != "active":
        raise UnauthorizedError("账号不可用，请联系管理员")
    return user
