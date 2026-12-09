"""调用主项目内部 agent 接口；wechat_demo 不 import 主项目代码。"""

from __future__ import annotations

import base64
import json
import urllib.error
import urllib.request
from datetime import UTC, datetime

from .config import Settings


class AgentClientError(RuntimeError):
    """主项目 agent 接口不可用。"""


def _post_internal_raw(
    settings: Settings,
    url: str,
    payload: dict[str, object],
    *,
    timeout: float,
) -> object:
    request = urllib.request.Request(
        url,
        data=json.dumps(payload, ensure_ascii=False).encode("utf-8"),
        headers={
            "Content-Type": "application/json",
            "X-Internal-Token": settings.internal_api_token,
        },
        method="POST",
    )
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            return json.loads(response.read().decode("utf-8"))
    except (urllib.error.URLError, TimeoutError, ValueError) as exc:
        raise AgentClientError("主项目接口请求失败") from exc


def _post_internal(
    settings: Settings,
    url: str,
    payload: dict[str, object],
    *,
    timeout: float,
) -> dict[str, object]:
    data = _post_internal_raw(settings, url, payload, timeout=timeout)
    if not isinstance(data, dict):
        raise AgentClientError("主项目接口返回格式异常")
    return data


def call_agent(
    settings: Settings,
    *,
    unionid: str | None,
    mp_openid: str,
    text: str,
) -> str:
    """把用户消息交给主项目编排器，返回最终回复文本。"""
    if not settings.chat_api_url or not settings.internal_api_token:
        raise AgentClientError("agent 接口未配置")

    local_now = datetime.now(UTC).astimezone()
    offset = local_now.utcoffset()
    offset_minutes = int(offset.total_seconds() // 60) if offset else 0
    payload: dict[str, object] = {
        "mp_openid": mp_openid,
        "text": text[:2000],
        "client_now": local_now.isoformat(),
        # 与 JS getTimezoneOffset 一致：UTC 减本地。
        "timezone_offset_minutes": -offset_minutes,
    }
    if unionid:
        payload["unionid"] = unionid

    data = _post_internal(settings, settings.chat_api_url, payload, timeout=60)
    message = str(data.get("message") or "").strip()
    if not message:
        raise AgentClientError("主项目接口没有返回内容")
    return message


def fetch_due_reminders(settings: Settings) -> list[dict[str, object]]:
    """只拉取到期提醒；生成由主项目 scheduler 负责。"""
    if not settings.reminder_due_url or not settings.internal_api_token:
        raise AgentClientError("提醒接口未配置")
    data = _post_internal_raw(
        settings,
        settings.reminder_due_url,
        {"limit": 20},
        timeout=30,
    )
    if not isinstance(data, list):
        raise AgentClientError("提醒接口返回格式异常")
    return [item for item in data if isinstance(item, dict)]


def ack_notification(
    settings: Settings,
    notification_id: str,
    *,
    status: str,
    reason: str | None = None,
) -> None:
    """回写提醒投递结果。"""
    marker = "/chat/command"
    if marker not in settings.chat_api_url or not settings.internal_api_token:
        raise AgentClientError("提醒接口未配置")
    base = settings.chat_api_url.rsplit(marker, 1)[0]
    _post_internal(
        settings,
        f"{base}/notifications/{notification_id}/ack",
        {"status": status, "reason": reason},
        timeout=15,
    )


def transcribe_voice(
    settings: Settings,
    audio: bytes,
    voice_format: str,
) -> str:
    """把服务号语音交给主项目腾讯云 ASR。"""
    if (
        not settings.voice_api_url
        or not settings.internal_api_token
        or not audio
    ):
        raise AgentClientError("语音接口未配置")
    data = _post_internal(
        settings,
        settings.voice_api_url,
        {
            "audio_base64": base64.b64encode(audio).decode("ascii"),
            "voice_format": voice_format or "amr",
        },
        timeout=60,
    )
    text = str(data.get("text") or "").strip()
    if not text:
        raise AgentClientError("语音没有识别出内容")
    return text


def request_bind_code(settings: Settings, mp_openid: str) -> str:
    """让主项目为当前服务号 openid 生成 6 位绑定码。"""
    if (
        not settings.chat_api_url
        or not settings.internal_api_token
        or not settings.bind_api_url
    ):
        raise AgentClientError("agent 接口未配置")
    data = _post_internal(
        settings,
        settings.bind_api_url,
        {"mp_openid": mp_openid},
        timeout=15,
    )
    code = str(data.get("code") or "").strip()
    if not code:
        raise AgentClientError("主项目没有返回绑定码")
    return code


def unbind_wechat(settings: Settings, mp_openid: str) -> bool:
    """让主项目删除当前服务号 openid 的绑定。"""
    if (
        not settings.chat_api_url
        or not settings.internal_api_token
        or not settings.unbind_api_url
    ):
        raise AgentClientError("agent 接口未配置")
    data = _post_internal(
        settings,
        settings.unbind_api_url,
        {"mp_openid": mp_openid},
        timeout=15,
    )
    return bool(data.get("unbound"))



def report_failure(
    settings: Settings,
    *,
    mp_openid: str,
    text: str,
    reason: str,
    stage: str = "wechat_api",
) -> None:
    """把服务号侧的超时/接口异常上报给主项目后台。"""
    if (
        not settings.failure_api_url
        or not settings.internal_api_token
    ):
        return
    _post_internal(
        settings,
        settings.failure_api_url,
        {
            "mp_openid": mp_openid,
            "text": text[:2000],
            "stage": stage,
            "reason": reason[:500],
        },
        timeout=10,
    )
