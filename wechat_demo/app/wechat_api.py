"""服务号侧微信 API：access_token、UnionID、客服消息与输入状态。

只被 wechat_demo 使用；主项目和小程序都不依赖这里的代码。
"""

from __future__ import annotations

import json
import logging
import threading
import time
import urllib.error
import urllib.parse
import urllib.request

from .config import Settings

logger = logging.getLogger(__name__)

WEIXIN_API = "https://api.weixin.qq.com"
TOKEN_REFRESH_AHEAD_SECONDS = 300
UNIONID_TTL_SECONDS = 3600
MAX_CUSTOM_TEXT_CHARS = 600

_token_lock = threading.Lock()
_token_cache: tuple[str, float] | None = None
_unionid_cache: dict[str, tuple[str, float]] = {}


class WeChatAPIError(RuntimeError):
    """微信接口失败；由后台任务兜底成可读提示。"""

    def __init__(self, message: str, *, errcode: int = 0) -> None:
        super().__init__(message)
        self.errcode = errcode


#: 额度/频率类错误：保留通知，等额度恢复后重试。
RETRYABLE_ERRCODES = {43004, 45009, 45047}


def is_retryable(error: Exception) -> bool:
    """判断是否属于“暂时发不出去，稍后可重试”的错误。"""
    return int(getattr(error, "errcode", 0) or 0) in RETRYABLE_ERRCODES


def _get_json(url: str, *, timeout: float = 10.0) -> dict[str, object]:
    try:
        with urllib.request.urlopen(url, timeout=timeout) as response:
            payload = json.loads(response.read().decode("utf-8"))
    except (urllib.error.URLError, TimeoutError, ValueError) as exc:
        raise WeChatAPIError("微信接口请求失败") from exc
    if not isinstance(payload, dict):
        raise WeChatAPIError("微信接口返回格式异常")
    return payload


def _post_json(
    url: str, payload: dict[str, object], *, timeout: float = 15.0
) -> dict[str, object]:
    body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
    request = urllib.request.Request(
        url,
        data=body,
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            data = json.loads(response.read().decode("utf-8"))
    except (urllib.error.URLError, TimeoutError, ValueError) as exc:
        raise WeChatAPIError("微信接口请求失败") from exc
    if not isinstance(data, dict):
        raise WeChatAPIError("微信接口返回格式异常")
    return data


def _raise_on_errcode(data: dict[str, object], action: str) -> None:
    errcode = int(data.get("errcode") or 0)
    if errcode:
        logger.warning("%s_failed", action, extra={"errcode": errcode})
        raise WeChatAPIError(f"微信接口失败：{errcode}", errcode=errcode)


def get_access_token(settings: Settings) -> str:
    """获取并缓存服务号 access_token。"""
    global _token_cache
    now = time.time()
    with _token_lock:
        if _token_cache is not None and _token_cache[1] > now:
            return _token_cache[0]

    if not settings.mp_app_id or not settings.mp_app_secret:
        raise WeChatAPIError("服务号 AppID/AppSecret 未配置")

    query = urllib.parse.urlencode(
        {
            "grant_type": "client_credential",
            "appid": settings.mp_app_id,
            "secret": settings.mp_app_secret,
        }
    )
    data = _get_json(f"{WEIXIN_API}/cgi-bin/token?{query}")
    _raise_on_errcode(data, "wechat_token")
    token = str(data.get("access_token") or "")
    expires_in = int(data.get("expires_in") or 7200)
    if not token:
        raise WeChatAPIError("微信 access_token 为空")

    with _token_lock:
        _token_cache = (
            token,
            now + max(60, expires_in - TOKEN_REFRESH_AHEAD_SECONDS),
        )
    return token


def _clear_token_cache() -> None:
    """access_token 被微信判定失效时，清缓存以便下一次重新获取。"""
    global _token_cache
    with _token_lock:
        _token_cache = None


def _is_token_error(error: Exception) -> bool:
    text = str(error)
    return any(code in text for code in ("40001", "40014", "42001"))


def _with_token_retry(settings: Settings, action):
    """执行一次微信接口调用；token 失效时清缓存并重试一次。"""
    token = get_access_token(settings)
    try:
        return action(token)
    except WeChatAPIError as exc:
        if not _is_token_error(exc):
            raise
        _clear_token_cache()
        return action(get_access_token(settings))


def get_unionid(settings: Settings, openid: str) -> str | None:
    """用服务号 openid 查询 UnionID；没有绑定开放平台时返回 None。"""
    now = time.time()
    cached = _unionid_cache.get(openid)
    if cached is not None and cached[1] > now:
        return cached[0] or None

    def fetch(token: str) -> dict[str, object]:
        query = urllib.parse.urlencode(
            {"access_token": token, "openid": openid, "lang": "zh_CN"}
        )
        data = _get_json(f"{WEIXIN_API}/cgi-bin/user/info?{query}")
        _raise_on_errcode(data, "wechat_user_info")
        return data

    data = _with_token_retry(settings, fetch)
    unionid = str(data.get("unionid") or "").strip()
    if unionid:
        _unionid_cache[openid] = (unionid, now + UNIONID_TTL_SECONDS)
    else:
        # 绑定开放平台后应立即生效，不要把空结果缓存 1 小时。
        _unionid_cache.pop(openid, None)
    return unionid or None


def download_media(settings: Settings, media_id: str) -> bytes:
    """下载用户发来的语音临时素材；token 失效时自动刷新重试。"""
    if not media_id:
        raise WeChatAPIError("语音 media_id 为空")

    def fetch(token: str) -> bytes:
        query = urllib.parse.urlencode(
            {"access_token": token, "media_id": media_id}
        )
        url = f"{WEIXIN_API}/cgi-bin/media/get?{query}"
        try:
            with urllib.request.urlopen(url, timeout=20) as response:
                content_type = response.headers.get_content_type()
                data = response.read()
        except (urllib.error.URLError, TimeoutError) as exc:
            raise WeChatAPIError("微信语音下载失败") from exc

        if content_type == "application/json":
            try:
                payload = json.loads(data.decode("utf-8"))
            except ValueError as exc:
                raise WeChatAPIError("微信语音返回格式异常") from exc
            _raise_on_errcode(payload, "wechat_media_download")
            raise WeChatAPIError("微信语音下载失败")
        return data

    return _with_token_retry(settings, fetch)


def send_template_message(
    settings: Settings,
    openid: str,
    content: str,
) -> None:
    """发服务号模板消息；用于提醒和早晚报。"""
    if not settings.template_id:
        raise WeChatAPIError("服务号模板消息未配置")
    def send(token: str) -> None:
        data = _post_json(
            f"{WEIXIN_API}/cgi-bin/message/template/send?access_token={token}",
            {
                "touser": openid,
                "template_id": settings.template_id,
                "data": {
                    "content": {"value": content.strip()[:600]},
                },
            },
        )
        _raise_on_errcode(data, "wechat_template_message")

    _with_token_retry(settings, send)


def send_typing(settings: Settings, openid: str) -> None:
    """显示“对方正在输入”；失败不影响正式回复。"""
    def send(token: str) -> None:
        data = _post_json(
            f"{WEIXIN_API}/cgi-bin/message/custom/typing?access_token={token}",
            {"touser": openid, "command": "Typing"},
        )
        _raise_on_errcode(data, "wechat_typing")

    _with_token_retry(settings, send)


def _clip_text(text: str) -> str:
    value = text.strip()
    if len(value) <= MAX_CUSTOM_TEXT_CHARS:
        return value
    return value[: MAX_CUSTOM_TEXT_CHARS - 1] + "…"


def send_customer_text(settings: Settings, openid: str, text: str) -> None:
    """发送客服消息文本；单条控制在 2048 字节以内。"""
    def send(token: str) -> None:
        data = _post_json(
            f"{WEIXIN_API}/cgi-bin/message/custom/send?access_token={token}",
            {
                "touser": openid,
                "msgtype": "text",
                "text": {"content": _clip_text(text)},
            },
        )
        _raise_on_errcode(data, "wechat_customer_message")

    _with_token_retry(settings, send)
