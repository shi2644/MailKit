"""邮箱绑定路由。"""

from __future__ import annotations

from fastapi import APIRouter, Depends, status
from shared.db.models import User
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import get_current_user
from app.core.config import settings
from app.core.db import get_db_session
from app.schemas.auth import MessageResponse
from app.schemas.auto_forward import ForwardTargetResponse
from app.schemas.mailbox import (
    BindingTestRequest,
    BindingTestResponse,
    MailboxBindRequest,
    MailboxCodeRequest,
    MailboxListResponse,
    MailboxResponse,
)
from app.services import auto_forward_service, binding_test_service, mailbox_service
from app.services.binding_test_sender import (
    BindingTestSender,
    get_binding_test_sender,
)
from app.services.code_sender import VerificationCodeSender, get_code_sender

router = APIRouter(prefix="/mailboxes", tags=["mailboxes"])


@router.get("/forward-target", response_model=ForwardTargetResponse)
async def get_forward_target(
    user: User = Depends(get_current_user),
) -> ForwardTargetResponse:
    """返回中心邮箱地址，供手动设置转发时填写。"""
    available = bool(
        settings.microsoft_client_id
        and settings.oauth_token_encryption_key.get_secret_value()
    )
    return ForwardTargetResponse(
        address=auto_forward_service.central_forward_address(),
        auto_forward_available=available,
    )


@router.post(
    "/verification-codes",
    status_code=status.HTTP_202_ACCEPTED,
    response_model=MessageResponse,
)
async def request_bind_code(
    payload: MailboxCodeRequest,
    session: AsyncSession = Depends(get_db_session),
    sender: VerificationCodeSender = Depends(get_code_sender),
) -> MessageResponse:
    """向待绑定邮箱发送验证码。"""
    await mailbox_service.request_bind_code(session, sender, payload.address)
    return MessageResponse(message="验证码已发送")


@router.post(
    "",
    status_code=status.HTTP_201_CREATED,
    response_model=MailboxResponse,
)
async def bind_mailbox(
    payload: MailboxBindRequest,
    user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_db_session),
) -> MailboxResponse:
    """校验验证码后绑定转发邮箱。"""
    mailbox = await mailbox_service.bind_mailbox(
        session,
        user,
        payload.address,
        payload.provider,
        payload.code,
    )
    return MailboxResponse.model_validate(mailbox)


@router.get("", response_model=MailboxListResponse)
async def list_mailboxes(
    user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_db_session),
) -> MailboxListResponse:
    """列出当前用户已绑定的邮箱。"""
    items = await mailbox_service.list_mailboxes(session, user)
    return MailboxListResponse(
        items=[MailboxResponse.model_validate(item) for item in items]
    )


@router.post(
    "/test-bindings",
    status_code=status.HTTP_201_CREATED,
    response_model=BindingTestResponse,
)
async def start_binding_test(
    payload: BindingTestRequest,
    user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_db_session),
    sender: BindingTestSender = Depends(get_binding_test_sender),
) -> BindingTestResponse:
    """发送绑定测试邮件，返回可轮询的测试记录。"""
    binding = await binding_test_service.start_binding_test(
        session,
        sender,
        user,
        payload.address,
        payload.provider,
        payload.code,
    )
    return BindingTestResponse.model_validate(binding)


@router.get(
    "/test-bindings/{test_id}",
    response_model=BindingTestResponse,
)
async def get_binding_test(
    test_id: str,
    user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_db_session),
) -> BindingTestResponse:
    """轮询绑定测试状态；成功后邮箱已自动激活。"""
    binding = await binding_test_service.get_binding_test(session, user, test_id)
    return BindingTestResponse.model_validate(binding)


@router.delete("/{mailbox_id}", response_model=MessageResponse)
async def unbind_mailbox(
    mailbox_id: str,
    user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_db_session),
) -> MessageResponse:
    """解绑邮箱。"""
    await mailbox_service.unbind_mailbox(session, user, mailbox_id)
    return MessageResponse(message="邮箱已解绑")
