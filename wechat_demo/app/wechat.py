"""微信服务号消息的验签、解析与被动回复。

只支持明文模式；安全模式（AES）留给后续接入。
"""

from __future__ import annotations

import hashlib
import hmac
import time
from dataclasses import dataclass

try:  # 更安全；复用 cove-api 镜像时该包可能不存在，退回标准库
    from defusedxml import ElementTree
except ImportError:  # pragma: no cover - 仅在精简运行镜像中触发
    from xml.etree import ElementTree


def check_signature(
    token: str, signature: str, timestamp: str, nonce: str
) -> bool:
    """校验微信服务器签名：sha1(sort(token, timestamp, nonce))。"""
    if not token or not signature or not timestamp or not nonce:
        return False
    raw = "".join(sorted((token, timestamp, nonce)))
    expected = hashlib.sha1(raw.encode("utf-8")).hexdigest()
    return hmac.compare_digest(expected, signature)


@dataclass(frozen=True)
class IncomingMessage:
    """微信推送的一条普通消息或事件。"""

    to_user: str
    from_user: str
    create_time: int
    msg_type: str
    content: str = ""
    msg_id: str = ""
    event: str = ""
    event_key: str = ""
    media_id: str = ""
    voice_format: str = ""


def _to_int(value: str) -> int:
    """微信的 CreateTime 是秒级时间戳；异常值按 0 处理。"""
    try:
        return int(value)
    except (TypeError, ValueError):
        return 0


def parse_message(xml_bytes: bytes) -> IncomingMessage:
    """解析微信 POST 的 XML；XXE 防护由 defusedxml 提供。"""
    root = ElementTree.fromstring(xml_bytes)

    def text(tag: str) -> str:
        return (root.findtext(tag) or "").strip()

    return IncomingMessage(
        to_user=text("ToUserName"),
        from_user=text("FromUserName"),
        create_time=_to_int(text("CreateTime")),
        msg_type=text("MsgType"),
        content=text("Content"),
        msg_id=text("MsgId"),
        event=text("Event"),
        event_key=text("EventKey"),
        media_id=text("MediaId"),
        voice_format=text("Format"),
    )


def _cdata(value: str) -> str:
    """把任意文本安全地放进 CDATA。"""
    return value.replace("]]>", "]]]]><![CDATA[>")


def build_text_reply(
    message: IncomingMessage, content: str, *, now: int | None = None
) -> str:
    """构造被动回复的 XML。

    被动回复必须在 5 秒内返回；ToUserName 是用户 openid，
    FromUserName 是服务号的原始 ID。
    """
    create_time = int(time.time()) if now is None else now
    return (
        "<xml>"
        f"<ToUserName><![CDATA[{_cdata(message.from_user)}]]></ToUserName>"
        f"<FromUserName><![CDATA[{_cdata(message.to_user)}]]></FromUserName>"
        f"<CreateTime>{create_time}</CreateTime>"
        "<MsgType><![CDATA[text]]></MsgType>"
        f"<Content><![CDATA[{_cdata(content)}]]></Content>"
        "</xml>"
    )
