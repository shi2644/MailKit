"""独立 FastAPI demo：微信服务号服务器配置 + 被动回复。"""

from __future__ import annotations

import logging

from fastapi import BackgroundTasks, FastAPI, HTTPException, Query, Request, Response
from fastapi.responses import PlainTextResponse

from .agent_client import (
    call_agent,
    report_failure,
    request_bind_code,
    transcribe_voice,
    unbind_wechat,
)
from .bot import reply_for
from .config import Settings, get_settings
from .poller import start_poller
from .wechat import build_text_reply, check_signature, parse_message
from .wechat_api import (
    download_media,
    get_access_token,
    get_unionid,
    send_customer_text,
    send_typing,
)

logger = logging.getLogger(__name__)

# 微信普通消息很小；限制体积并拒绝 DTD，避免公开端点被 XML bomb 打。
MAX_BODY_BYTES = 64 * 1024

BIND_COMMANDS = {"绑定", "绑定服务号", "绑定微信", "重新绑定"}
UNBIND_COMMANDS = {
    "解绑",
    "解绑服务号",
    "解除绑定",
    "解除服务号绑定",
    "取消绑定",
    "取消绑定服务号",
}


def _send_typing_quietly(settings: Settings, openid: str) -> None:
    try:
        send_typing(settings, openid)
    except Exception as exc:  # noqa: BLE001 - 输入状态失败不影响回复
        logger.info("wechat_typing_failed", extra={"error": type(exc).__name__})


def handle_bind_request(settings: Settings, openid: str) -> None:
    """后台任务：生成绑定码并发给用户。"""
    _send_typing_quietly(settings, openid)
    try:
        code = request_bind_code(settings, openid)
        send_customer_text(
            settings,
            openid,
            f"绑定码：{code}\n"
            "请在小程序或 H5「我的 → 绑定服务号」输入，10 分钟内有效。",
        )
    except Exception as exc:
        logger.warning("wechat_bind_code_failed", exc_info=exc)
        try:
            send_customer_text(
                settings, openid, "绑定码生成失败，请稍后再试。"
            )
        except Exception as fallback_exc:
            logger.warning("wechat_bind_fallback_failed", exc_info=fallback_exc)


def handle_unbind_request(settings: Settings, openid: str) -> None:
    """后台任务：解除服务号绑定并发确认消息。"""
    _send_typing_quietly(settings, openid)
    try:
        unbound = unbind_wechat(settings, openid)
        if unbound:
            message = (
                "已解除服务号绑定。\n"
                "之后要继续使用，请先发送「绑定」获取绑定码，"
                "再在 H5 或小程序「我的 → 绑定服务号」完成绑定。"
            )
        else:
            message = "当前服务号还没有绑定账号。发送「绑定」获取绑定码。"
        send_customer_text(settings, openid, message)
    except Exception as exc:
        logger.warning("wechat_unbind_failed", exc_info=exc)
        try:
            send_customer_text(settings, openid, "解绑失败，请稍后再试。")
        except Exception as fallback_exc:
            logger.warning("wechat_unbind_fallback_failed", exc_info=fallback_exc)


def handle_voice_with_agent(
    settings: Settings,
    openid: str,
    media_id: str,
    voice_format: str,
) -> None:
    """后台任务：下载服务号语音 → 主项目 ASR → agent。"""
    try:
        _send_typing_quietly(settings, openid)
        audio = download_media(settings, media_id)
        text = transcribe_voice(settings, audio, voice_format or "amr")
        handle_text_with_agent(settings, openid, text)
    except Exception as exc:
        logger.warning("wechat_voice_failed", exc_info=exc)
        try:
            report_failure(
                settings,
                mp_openid=openid,
                text="[voice]",
                reason=f"{type(exc).__name__}: {exc}",
                stage="wechat_voice",
            )
        except Exception as report_exc:
            logger.warning("wechat_failure_report_failed", exc_info=report_exc)
        try:
            send_customer_text(settings, openid, "语音没听清，请再发一次或直接发文字。")
        except Exception as fallback_exc:
            logger.warning("wechat_voice_fallback_failed", exc_info=fallback_exc)


def handle_text_with_agent(settings: Settings, openid: str, text: str) -> None:
    """后台任务：UnionID/服务号 openid → 主项目 agent → 客服消息。

    微信要求 5 秒内响应，所以这里在后台跑；主项目再慢也不影响回调。
    """
    try:
        _send_typing_quietly(settings, openid)

        unionid = get_unionid(settings, openid)
        logger.info("wechat_unionid_resolved has_unionid=%s", bool(unionid))
        reply = call_agent(
            settings,
            unionid=unionid,
            mp_openid=openid,
            text=text,
        )
        send_customer_text(settings, openid, reply)
    except Exception as exc:
        logger.warning("wechat_agent_failed", exc_info=exc)
        try:
            report_failure(
                settings,
                mp_openid=openid,
                text=text,
                reason=f"{type(exc).__name__}: {exc}",
                stage="wechat_text",
            )
        except Exception as report_exc:
            logger.warning("wechat_failure_report_failed", exc_info=report_exc)
        try:
            send_customer_text(settings, openid, "我这边卡了一下，请稍后再试。")
        except Exception as fallback_exc:
            logger.warning("wechat_agent_fallback_failed", exc_info=fallback_exc)


def create_app(settings: Settings | None = None) -> FastAPI:
    """创建 demo 应用；测试时可传入独立 Settings。"""
    app = FastAPI(title="WeChat Service Account Demo", version="0.1.0")
    app.state.settings = settings or get_settings()
    start_poller(app.state.settings)

    @app.get("/health")
    async def health() -> dict[str, bool]:
        return {"ok": True}

    @app.get("/wechat", response_class=PlainTextResponse)
    async def verify(
        signature: str = Query(default=""),
        timestamp: str = Query(default=""),
        nonce: str = Query(default=""),
        echostr: str = Query(default=""),
    ) -> str:
        """微信后台保存服务器配置时的 URL 校验。"""
        current: Settings = app.state.settings
        if not check_signature(current.token, signature, timestamp, nonce):
            raise HTTPException(status_code=403, detail="invalid signature")
        return echostr

    @app.post("/wechat")
    async def receive(
        request: Request,
        background_tasks: BackgroundTasks,
        signature: str = Query(default=""),
        timestamp: str = Query(default=""),
        nonce: str = Query(default=""),
        encrypt_type: str = Query(default=""),
        msg_signature: str = Query(default=""),
    ) -> Response:
        """接收用户消息，5 秒内响应；文本结果异步走客服消息。"""
        current: Settings = app.state.settings
        if encrypt_type == "aes" or msg_signature:
            raise HTTPException(
                status_code=400,
                detail=(
                    "demo 只支持明文模式；请到服务号后台把"
                    "「消息加解密方式」改为「明文模式」"
                ),
            )
        if not check_signature(current.token, signature, timestamp, nonce):
            raise HTTPException(status_code=403, detail="invalid signature")

        body = await request.body()
        if len(body) > MAX_BODY_BYTES:
            raise HTTPException(status_code=413, detail="xml too large")
        upper = body.upper()
        if b"<!DOCTYPE" in upper or b"<!ENTITY" in upper:
            raise HTTPException(status_code=400, detail="unsupported xml")
        try:
            message = parse_message(body)
        except Exception as exc:
            logger.warning("wechat_parse_failed", exc_info=exc)
            raise HTTPException(status_code=400, detail="invalid xml") from exc

        logger.info(
            "wechat_incoming",
            extra={
                "msg_type": message.msg_type,
                "event": message.event,
                "openid": message.from_user,
            },
        )

        # 文本交给主项目 agent；立即返回空串，结果用客服消息异步送达。
        if message.msg_type == "text" and current.agent_enabled:
            text = message.content.strip()
            if text:
                # 先同步确认 access_token 可用：IP 白名单/密钥错时直接告诉用户，
                # 避免后台任务静默失败。
                try:
                    get_access_token(current)
                except Exception as exc:  # noqa: BLE001 - 预检失败走被动回复
                    logger.warning(
                        "wechat_agent_preflight_failed",
                        extra={"error": type(exc).__name__},
                    )
                    content = "服务号还没配置好（微信接口不可用），请稍后再试。"
                    xml = build_text_reply(message, content)
                    return Response(content=xml, media_type="application/xml")

                if text in UNBIND_COMMANDS:
                    background_tasks.add_task(
                        handle_unbind_request,
                        current,
                        message.from_user,
                    )
                elif text in BIND_COMMANDS:
                    background_tasks.add_task(
                        handle_bind_request,
                        current,
                        message.from_user,
                    )
                else:
                    background_tasks.add_task(
                        handle_text_with_agent,
                        current,
                        message.from_user,
                        text,
                    )
            return Response(content="", media_type="text/plain")

        # 语音：下载 MediaId → 主项目 ASR → agent；同样异步走客服消息。
        if message.msg_type == "voice" and current.agent_enabled:
            try:
                get_access_token(current)
            except Exception as exc:  # noqa: BLE001 - 预检失败走被动回复
                logger.warning(
                    "wechat_voice_preflight_failed",
                    extra={"error": type(exc).__name__},
                )
                xml = build_text_reply(
                    message, "服务号还没配置好（微信接口不可用），请稍后再试。"
                )
                return Response(content=xml, media_type="application/xml")
            background_tasks.add_task(
                handle_voice_with_agent,
                current,
                message.from_user,
                message.media_id,
                message.voice_format,
            )
            return Response(content="", media_type="text/plain")

        content = reply_for(message)
        if content is None:
            return Response(content="", media_type="text/plain")
        xml = build_text_reply(message, content)
        return Response(content=xml, media_type="application/xml")

    return app


app = create_app()
