"""腾讯云一句话识别；小程序和服务号语音共用。"""

from __future__ import annotations

import asyncio
import base64
import logging

from app.core.config import settings
from app.core.errors import ServiceUnavailableError

logger = logging.getLogger(__name__)

SUPPORTED_FORMATS = {
    "wav",
    "pcm",
    "ogg-opus",
    "speex",
    "silk",
    "mp3",
    "m4a",
    "aac",
    "amr",
}
MAX_AUDIO_BYTES = 3 * 1024 * 1024


def _recognize(
    audio: bytes,
    voice_format: str,
    *,
    secret_id: str,
    secret_key: str,
    region: str,
    engine: str,
) -> str:
    try:
        from tencentcloud.asr.v20190614 import asr_client, models
        from tencentcloud.common import credential
        from tencentcloud.common.profile.client_profile import ClientProfile
        from tencentcloud.common.profile.http_profile import HttpProfile
    except ImportError as exc:  # pragma: no cover - 依赖缺失时给出明确错误
        raise ServiceUnavailableError("语音识别 SDK 未安装") from exc

    try:
        cred = credential.Credential(secret_id, secret_key)
        http_profile = HttpProfile(endpoint="asr.tencentcloudapi.com")
        client_profile = ClientProfile(httpProfile=http_profile)
        client = asr_client.AsrClient(cred, region, client_profile)

        request = models.SentenceRecognitionRequest()
        request.EngSerViceType = engine
        request.SourceType = 1
        request.VoiceFormat = voice_format
        request.Data = base64.b64encode(audio).decode("ascii")
        request.DataLen = len(audio)
        request.ProjectId = 0
        request.SubServiceType = 2
        response = client.SentenceRecognition(request)
        return str(response.Result or "").strip()
    except ServiceUnavailableError:
        raise
    except Exception as exc:  # noqa: BLE001 - SDK 异常统一转业务错误
        logger.warning("tencent_asr_failed", extra={"error": type(exc).__name__})
        raise ServiceUnavailableError("语音识别失败，请稍后重试") from exc


async def transcribe(audio: bytes, voice_format: str = "mp3") -> str:
    """把短语音转成文字；上限 60 秒 / 3MB。"""
    secret_id = settings.tencent_asr_secret_id.get_secret_value()
    secret_key = settings.tencent_asr_secret_key.get_secret_value()
    if not secret_id or not secret_key:
        raise ServiceUnavailableError("语音识别未配置")

    fmt = (voice_format or "mp3").strip().lower()
    if fmt not in SUPPORTED_FORMATS:
        raise ServiceUnavailableError(f"暂不支持 {fmt} 语音格式")
    if not audio:
        raise ServiceUnavailableError("语音内容为空")
    if len(audio) > MAX_AUDIO_BYTES:
        raise ServiceUnavailableError("语音过长，请控制在 60 秒以内")

    # 微信语音消息是 AMR/Speex 8k；小程序录音是 mp3 16k。按格式选引擎，
    # 避免服务号语音被固定到 16k_zh 后识别失败。
    engine = settings.tencent_asr_engine
    if fmt in {"amr", "speex"} and engine.startswith("16k"):
        engine = "8k_zh"
    text = await asyncio.to_thread(
        _recognize,
        audio,
        fmt,
        secret_id=secret_id,
        secret_key=secret_key,
        region=settings.tencent_asr_region,
        engine=engine,
    )
    if not text:
        raise ServiceUnavailableError("没有识别出内容，请再说一遍")
    return text
