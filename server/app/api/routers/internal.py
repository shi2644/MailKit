"""服务间接口：服务号适配器复用主项目的 agent 编排。

只允许持有 INTERNAL_API_TOKEN 的调用方访问；小程序不依赖本模块。
"""

from __future__ import annotations

import base64
import hmac

from fastapi import APIRouter, Depends, Header, HTTPException
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.core.db import get_db_session
from app.core.errors import ServiceUnavailableError, UnauthorizedError
from app.repositories import user_repository
from app.schemas.internal import (
    InternalBindCodeRequest,
    InternalBindCodeResponse,
    InternalChatRequest,
    InternalChatResponse,
    InternalFailureRequest,
    InternalFailureResponse,
    InternalSimulationRequest,
    InternalSimulationResponse,
    InternalWeChatUnbindRequest,
    InternalWeChatUnbindResponse,
)
from app.schemas.reminder import (
    NotificationAckRequest,
    ReminderDeliveryResponse,
)
from app.schemas.voice import InternalVoiceRequest, VoiceTextResponse
from app.services import (
    chat_failure_service,
    chat_orchestrator,
    reminder_service,
    simulation_service,
    voice_service,
    wechat_bind_service,
)

router = APIRouter(prefix="/internal", tags=["internal"])


async def require_internal_token(
    x_internal_token: str = Header(default="", alias="X-Internal-Token"),
) -> None:
    """校验服务间令牌；未配置时直接关闭接口。"""
    expected = settings.internal_api_token.get_secret_value()
    if not expected:
        raise ServiceUnavailableError("内部接口未配置")
    if not hmac.compare_digest(expected, x_internal_token):
        raise UnauthorizedError("内部接口鉴权失败")


@router.post(
    "/reminders/tick",
    response_model=list[ReminderDeliveryResponse],
)
async def reminder_tick(
    _: None = Depends(require_internal_token),
    session: AsyncSession = Depends(get_db_session),
) -> list[ReminderDeliveryResponse]:
    """服务号适配器定时拉取：生成近期提醒并返回已到期通知。"""
    due = await reminder_service.tick(session)
    return [
        ReminderDeliveryResponse(
            id=item.id,
            type=item.type,
            title=item.title,
            body=item.body,
            scheduled_at=item.scheduled_at,
            mp_openid=item.mp_openid,
            deeplink=item.deeplink,
        )
        for item in due
    ]


@router.post(
    "/reminders/due",
    response_model=list[ReminderDeliveryResponse],
)
async def reminder_due(
    _: None = Depends(require_internal_token),
    session: AsyncSession = Depends(get_db_session),
) -> list[ReminderDeliveryResponse]:
    """只读到期通知；生成由后端 scheduler 负责。"""
    due = await reminder_service.due(session)
    return [
        ReminderDeliveryResponse(
            id=item.id,
            type=item.type,
            title=item.title,
            body=item.body,
            scheduled_at=item.scheduled_at,
            mp_openid=item.mp_openid,
            deeplink=item.deeplink,
        )
        for item in due
    ]


@router.post("/notifications/{notification_id}/ack")
async def acknowledge_notification(
    notification_id: str,
    payload: NotificationAckRequest,
    _: None = Depends(require_internal_token),
    session: AsyncSession = Depends(get_db_session),
) -> dict[str, str]:
    """服务号适配器回写投递结果。"""
    await reminder_service.ack(
        session,
        notification_id,
        status=payload.status,
        reason=payload.reason,
    )
    return {"status": "ok"}


@router.post(
    "/simulation/send",
    response_model=InternalSimulationResponse,
)
async def send_simulation(
    payload: InternalSimulationRequest,
    _: None = Depends(require_internal_token),
    session: AsyncSession = Depends(get_db_session),
) -> InternalSimulationResponse:
    """后台模拟测试：发送一封邮件并记录处理追踪。"""
    try:
        run = await simulation_service.send_simulation(
            session,
            simulation_service.get_simulation_sender(),
            target_email=payload.target_email,
            kind=payload.kind,
            subject=payload.subject,
            body=payload.body,
            created_by=payload.created_by,
        )
    except Exception as exc:  # noqa: BLE001 - 地址/发送异常返回给后台
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return InternalSimulationResponse(
        id=run.id,
        status=run.status,
        subject=run.subject,
        error=run.error,
    )


@router.post("/voice/transcribe", response_model=VoiceTextResponse)
async def internal_transcribe_voice(
    payload: InternalVoiceRequest,
    _: None = Depends(require_internal_token),
) -> VoiceTextResponse:
    """服务号适配器把语音 base64 交给主项目 ASR。"""
    try:
        audio = base64.b64decode(payload.audio_base64, validate=True)
    except (ValueError, TypeError) as exc:
        raise HTTPException(status_code=400, detail="invalid audio") from exc
    text = await voice_service.transcribe(audio, payload.voice_format)
    return VoiceTextResponse(text=text)


@router.post("/wechat/bind-code", response_model=InternalBindCodeResponse)
async def issue_bind_code(
    payload: InternalBindCodeRequest,
    _: None = Depends(require_internal_token),
    session: AsyncSession = Depends(get_db_session),
) -> InternalBindCodeResponse:
    """服务号发「绑定」时生成一次性绑定码。"""
    code, expires_in = await wechat_bind_service.issue_code(session, payload.mp_openid)
    await session.commit()
    return InternalBindCodeResponse(code=code, expires_in=expires_in)


@router.post(
    "/wechat/unbind",
    response_model=InternalWeChatUnbindResponse,
)
async def internal_unbind_wechat(
    payload: InternalWeChatUnbindRequest,
    _: None = Depends(require_internal_token),
    session: AsyncSession = Depends(get_db_session),
) -> InternalWeChatUnbindResponse:
    """服务号发「解绑」时删除绑定；之后必须重新绑定才能使用。"""
    user = await user_repository.get_user_by_mp_openid(session, payload.mp_openid)
    if user is None:
        return InternalWeChatUnbindResponse(
            unbound=False,
            message="当前服务号还没有绑定账号。",
        )
    await wechat_bind_service.unbind(session, user)
    return InternalWeChatUnbindResponse(
        unbound=True,
        message="已解除服务号绑定。",
    )


@router.post("/chat/failure", response_model=InternalFailureResponse)
async def report_chat_failure(
    payload: InternalFailureRequest,
    _: None = Depends(require_internal_token),
    session: AsyncSession = Depends(get_db_session),
) -> InternalFailureResponse:
    """服务号适配器上报请求超时/接口异常，后台集中查看原因。"""
    user = await user_repository.find_wechat_user(
        session,
        unionid=payload.unionid,
        mp_openid=payload.mp_openid,
    )
    recorded = await chat_failure_service.record_failure(
        user_id=user.id if user is not None else None,
        session_id=None,
        source="wechat",
        stage=payload.stage,
        request_text=payload.text or "[voice]",
        reason=payload.reason,
        detail=(
            f"mp_openid={payload.mp_openid}" if payload.mp_openid else None
        ),
    )
    return InternalFailureResponse(recorded=recorded)


@router.post("/chat/command", response_model=InternalChatResponse)
async def chat_command(
    payload: InternalChatRequest,
    _: None = Depends(require_internal_token),
    session: AsyncSession = Depends(get_db_session),
) -> InternalChatResponse:
    """按服务号 openid 找到账号；未绑定时创建访客账号继续聊天。

    未绑定用户可以使用助手；之后通过服务号「绑定」和 App 绑定码
    关联账号。仅凭 UnionID 不自动恢复绑定，避免解绑被绕过。
    """
    created = False
    if payload.mp_openid:
        user = await user_repository.get_user_by_mp_openid(
            session, payload.mp_openid
        )
    else:
        user = await user_repository.find_wechat_user(
            session,
            unionid=payload.unionid,
        )
    if user is None:
        if not payload.mp_openid:
            return InternalChatResponse(
                intent="bind",
                message="还没找到你的账号，请先在服务号发送「绑定」获取绑定码。",
                user_id="",
                created=False,
                needs_binding=True,
            )
        user, created = await user_repository.get_or_create_mp_guest(
            session, mp_openid=payload.mp_openid
        )

    if (
        payload.unionid
        and not user.wechat_unionid
        and user.login_email is not None
    ):
        user.wechat_unionid = payload.unionid
        await session.flush()

    # 不传 session_id：复用该用户最近一次会话，实现两端聊天记录共享。
    try:
        result = await chat_orchestrator.orchestrate(
            session,
            user,
            payload.text,
            confirm=payload.confirm,
            session_id=None,
            client_now=payload.client_now,
            timezone_offset_minutes=payload.timezone_offset_minutes,
            source="wechat",
        )
    except Exception as exc:  # noqa: BLE001 - 记录后继续抛出，适配器负责兜底回复
        await chat_failure_service.record_failure(
            user_id=user.id,
            session_id=None,
            source="wechat",
            stage="orchestrate",
            request_text=payload.text,
            reason=f"{type(exc).__name__}: {exc}",
        )
        raise
    if not result.message.strip():
        await chat_failure_service.record_failure(
            user_id=user.id,
            session_id=result.session_id,
            source="wechat",
            stage="empty_reply",
            request_text=payload.text,
            reason="empty assistant message",
        )
        result.message = "我这边没有生成有效回复，请换个说法或稍后再试。"
    await session.commit()
    return InternalChatResponse(
        **result.model_dump(),
        user_id=user.id,
        created=created,
    )
