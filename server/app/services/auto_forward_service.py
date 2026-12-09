"""Outlook 自动转发规则配置业务规则。

流程：设备码授权 → 校验授权账号 → Graph 创建收件箱转发规则 → 保存加密凭证。
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

from shared.db.models import MailboxOAuthCredential, OAuthFlow, User
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.core.crypto import get_token_cipher
from app.core.errors import DomainError, NotFoundError, ServiceUnavailableError
from app.repositories import mailbox_repository
from app.schemas.auto_forward import (
    AutoForwardStartResponse,
    AutoForwardStateResponse,
    AutoForwardStatusResponse,
)
from app.services.microsoft_graph import (
    CONSENT_REQUIRED_CODE,
    MicrosoftAuthError,
    MicrosoftGraphClient,
)

MICROSOFT_PROVIDERS = frozenset({"outlook", "microsoft", "office365", "m365"})
_FLOW_SUCCEEDED = "succeeded"
_FLOW_FAILED = "failed"
_FLOW_EXPIRED = "expired"
_FLOW_PENDING = "pending"


def is_microsoft_provider(provider: str) -> bool:
    """判断邮箱是否支持 Microsoft Graph 自动配置。"""
    return provider.strip().lower() in MICROSOFT_PROVIDERS


def central_forward_address() -> str:
    """返回中心转发地址；未配置时抛出 503。"""
    address = (
        settings.central_forward_address.strip() or settings.smtp_username.strip()
    )
    if not address:
        raise ServiceUnavailableError("中心转发地址未配置")
    return address


def admin_consent_url() -> str | None:
    """生成学校 IT 可点击的管理员授权链接。

    管理员在浏览器打开并批准后，该学校租户内的所有用户都可以直接使用，
    不需要逐个申请。链接只包含公开的 Client ID，不含任何密钥。
    """
    client_id = settings.microsoft_client_id.strip()
    if not client_id:
        return None
    tenant = settings.microsoft_tenant.strip() or "organizations"
    base = settings.microsoft_login_base_url.rstrip("/")
    return f"{base}/{tenant}/adminconsent?client_id={client_id}"


def _as_utc(value: datetime) -> datetime:
    """把 SQLite 返回的无时区时间按 UTC 处理。"""
    return value if value.tzinfo is not None else value.replace(tzinfo=UTC)


async def start_flow(
    session: AsyncSession,
    user: User,
    mailbox_id: str,
    client: MicrosoftGraphClient,
) -> AutoForwardStartResponse:
    """发起设备码授权。

    Args:
        session: 数据库会话。
        user: 当前用户。
        mailbox_id: 待配置邮箱。
        client: Microsoft 客户端。

    Raises:
        NotFoundError: 邮箱不存在或不属于当前用户。
        DomainError: 邮箱类型不支持自动配置。
    """
    mailbox = await mailbox_repository.get_owned_active(
        session, mailbox_id, user.id
    )
    if mailbox is None:
        raise NotFoundError("邮箱不存在或已解绑")
    if not is_microsoft_provider(mailbox.provider):
        raise DomainError("只有 Outlook / Microsoft 365 邮箱支持自动配置转发")
    central_forward_address()

    cipher = get_token_cipher()
    device = await client.request_device_code()
    flow = OAuthFlow(
        user_id=user.id,
        mailbox_id=mailbox.id,
        provider="microsoft",
        device_code_encrypted=cipher.encrypt(device.device_code),
        user_code=device.user_code,
        verification_uri=device.verification_uri,
        interval_seconds=device.interval,
        status=_FLOW_PENDING,
        expires_at=datetime.now(UTC) + timedelta(seconds=device.expires_in),
    )
    session.add(flow)
    await session.commit()
    await session.refresh(flow)

    return AutoForwardStartResponse(
        flow_id=flow.id,
        user_code=device.user_code,
        verification_uri=device.verification_uri,
        expires_in=device.expires_in,
        interval=device.interval,
        message=device.message,
    )


async def poll_flow(
    session: AsyncSession,
    user: User,
    mailbox_id: str,
    flow_id: str,
    client: MicrosoftGraphClient,
) -> AutoForwardStatusResponse:
    """轮询授权状态；授权完成后自动创建转发规则。

    Args:
        session: 数据库会话。
        user: 当前用户。
        mailbox_id: 邮箱 ID。
        flow_id: `start_flow` 返回的流程 ID。
        client: Microsoft 客户端。

    Raises:
        NotFoundError: 流程或邮箱不存在、不属于当前用户。
    """
    flow = await session.get(OAuthFlow, flow_id)
    if (
        flow is None
        or flow.user_id != user.id
        or flow.mailbox_id != mailbox_id
    ):
        raise NotFoundError("授权流程不存在或已失效")

    mailbox = await mailbox_repository.get_owned_active(
        session, mailbox_id, user.id
    )
    if mailbox is None:
        raise NotFoundError("邮箱不存在或已解绑")

    if flow.status == _FLOW_SUCCEEDED:
        credential = await session.scalar(
            select(MailboxOAuthCredential).where(
                MailboxOAuthCredential.mailbox_id == mailbox.id
            )
        )
        return AutoForwardStatusResponse(
            status="succeeded",
            message="已自动配置转发规则",
            configured=True,
            account_email=credential.account_email if credential else None,
            rule_id=credential.rule_id if credential else None,
        )
    if flow.status == _FLOW_FAILED:
        return _failed_response(flow)
    if flow.status == _FLOW_EXPIRED:
        return AutoForwardStatusResponse(
            status="expired", message="授权已过期，请重新发起"
        )

    if _as_utc(flow.expires_at) <= datetime.now(UTC):
        _mark_failed(flow, _FLOW_EXPIRED, "授权已过期，请重新发起")
        await session.commit()
        return AutoForwardStatusResponse(
            status="expired", message="授权已过期，请重新发起"
        )

    cipher = get_token_cipher()
    if not flow.device_code_encrypted:
        _mark_failed(flow, _FLOW_EXPIRED, "授权已过期，请重新发起")
        await session.commit()
        return AutoForwardStatusResponse(
            status="expired", message="授权已过期，请重新发起"
        )

    try:
        token = await client.poll_device_token(
            cipher.decrypt(flow.device_code_encrypted)
        )
    except MicrosoftAuthError as exc:
        _mark_failed(flow, _FLOW_FAILED, exc.message, exc.code)
        await session.commit()
        return _failed_response(flow)

    if token is None:
        return AutoForwardStatusResponse(
            status="pending", message="等待你在 Microsoft 页面完成授权"
        )

    if not token.refresh_token:
        _mark_failed(
            flow,
            _FLOW_FAILED,
            "授权未返回刷新令牌，请检查 Azure 应用是否勾选 offline_access",
        )
        await session.commit()
        return AutoForwardStatusResponse(
            status="failed",
            message="授权未返回刷新令牌，请检查 Azure 应用是否勾选 offline_access",
        )

    try:
        profile = await client.get_profile(token.access_token)
        if mailbox.address.strip().lower() not in profile.addresses:
            account = (
                profile.addresses[0] if profile.addresses else profile.display_name
            )
            message = (
                f"授权账号 {account or '未知'} 与绑定邮箱 "
                f"{mailbox.address} 不一致，请重新授权"
            )
            _mark_failed(flow, _FLOW_FAILED, message)
            await session.commit()
            return AutoForwardStatusResponse(status="failed", message=message)

        rule_id = await client.ensure_forward_rule(
            token.access_token,
            central_forward_address(),
            settings.auto_forward_rule_name,
        )
    except MicrosoftAuthError as exc:
        _mark_failed(flow, _FLOW_FAILED, exc.message, exc.code)
        await session.commit()
        return _failed_response(flow)

    await _save_credential(
        session,
        mailbox.id,
        account_email=(profile.addresses[0] if profile.addresses else mailbox.address),
        refresh_token=token.refresh_token,
        scopes=token.scope,
        rule_id=rule_id,
        rule_name=settings.auto_forward_rule_name,
    )
    flow.status = _FLOW_SUCCEEDED
    flow.device_code_encrypted = None
    flow.error_message = None
    await session.commit()

    return AutoForwardStatusResponse(
        status="succeeded",
        message="已自动配置转发规则，之后的邮件会自动进入 MailKit",
        configured=True,
        account_email=profile.addresses[0] if profile.addresses else mailbox.address,
        rule_id=rule_id,
    )


async def get_state(
    session: AsyncSession,
    user: User,
    mailbox_id: str,
) -> AutoForwardStateResponse:
    """返回邮箱当前的自动转发配置状态。"""
    mailbox = await mailbox_repository.get_owned_active(
        session, mailbox_id, user.id
    )
    if mailbox is None:
        raise NotFoundError("邮箱不存在或已解绑")

    credential = await session.scalar(
        select(MailboxOAuthCredential).where(
            MailboxOAuthCredential.mailbox_id == mailbox.id
        )
    )
    if credential is None:
        return AutoForwardStateResponse(configured=False)
    return AutoForwardStateResponse(
        configured=bool(credential.rule_id),
        account_email=credential.account_email,
        rule_id=credential.rule_id,
        rule_name=credential.rule_name,
        updated_at=_as_utc(credential.updated_at),
    )


def _mark_failed(
    flow: OAuthFlow,
    status: str,
    message: str,
    code: str = "",
) -> None:
    """把流程标记为失败或过期，并清除敏感设备码。"""
    flow.status = status
    flow.error_message = message[:300]
    flow.failure_code = code[:50] if code else None
    flow.device_code_encrypted = None


def _failed_response(flow: OAuthFlow) -> AutoForwardStatusResponse:
    """构造失败响应；需要管理员批准时附带授权链接。"""
    needs_consent = flow.failure_code == CONSENT_REQUIRED_CODE
    return AutoForwardStatusResponse(
        status="failed",
        message=flow.error_message or "自动配置失败，请重试",
        needs_admin_consent=needs_consent,
        admin_consent_url=admin_consent_url() if needs_consent else None,
    )


async def _save_credential(
    session: AsyncSession,
    mailbox_id: str,
    *,
    account_email: str,
    refresh_token: str,
    scopes: str,
    rule_id: str,
    rule_name: str,
) -> None:
    """写入或更新加密的 OAuth 凭证。"""
    cipher = get_token_cipher()
    encrypted = cipher.encrypt(refresh_token)
    credential = await session.scalar(
        select(MailboxOAuthCredential).where(
            MailboxOAuthCredential.mailbox_id == mailbox_id
        )
    )
    if credential is None:
        session.add(
            MailboxOAuthCredential(
                mailbox_id=mailbox_id,
                provider="microsoft",
                account_email=account_email,
                refresh_token_encrypted=encrypted,
                scopes=scopes,
                rule_id=rule_id,
                rule_name=rule_name,
            )
        )
        return

    credential.account_email = account_email
    credential.refresh_token_encrypted = encrypted
    credential.scopes = scopes
    credential.rule_id = rule_id
    credential.rule_name = rule_name
