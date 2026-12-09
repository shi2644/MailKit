"""Demo 的回复逻辑：不查库、不调模型，方便先跑通链路。"""

from __future__ import annotations

from datetime import datetime
from zoneinfo import ZoneInfo

from .wechat import IncomingMessage

TZ = ZoneInfo("Asia/Shanghai")

WELCOME = "你好，我是 MailKit 小满（demo）。\n发送「帮助」查看可用指令。"

HELP = (
    "可用指令：\n"
    "1. 你好 / hi\n"
    "2. 时间\n"
    "3. 提醒我 ...（demo 只回执，不落库）\n"
    "4. 帮助\n"
    "其他内容会原样回显。"
)


def reply_for(message: IncomingMessage) -> str | None:
    """按消息类型返回文本；返回 None 表示不回复。"""
    if message.msg_type == "event":
        if message.event == "subscribe":
            return WELCOME
        if message.event == "CLICK":
            return f"收到菜单点击：{message.event_key or '未命名'}\n\n{HELP}"
        return None

    if message.msg_type == "text":
        text = message.content.strip()
        lowered = text.lower()
        if lowered in {"帮助", "help", "?", "？"}:
            return HELP
        if lowered in {"你好", "hi", "hello", "哈喽"}:
            return "你好，我是 MailKit 小满（demo）。今天想先聊点什么？"
        if lowered in {"时间", "现在几点", "几点"}:
            return f"现在是 {datetime.now(TZ):%Y-%m-%d %H:%M:%S}（Asia/Shanghai）。"
        if text.startswith("提醒我"):
            title = text.removeprefix("提醒我").strip() or "（未写内容）"
            return (
                f"收到提醒请求：{title}\n\n"
                "demo 暂未落库；下一步接日程服务后这里会创建提醒。"
            )
        return f"收到：{text}\n\ndemo 已原样回显。发送「帮助」查看可用指令。"

    if message.msg_type == "voice":
        return "收到语音。demo 还没接 ASR，先发文字试试。"
    if message.msg_type == "image":
        return "收到图片。demo 暂不支持图片理解。"
    if message.msg_type == "location":
        return "收到位置。demo 暂不处理位置消息。"

    return None
