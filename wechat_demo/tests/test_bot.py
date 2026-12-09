from __future__ import annotations

from app.bot import reply_for
from app.wechat import IncomingMessage


def _message(msg_type: str, content: str = "", event: str = "") -> IncomingMessage:
    return IncomingMessage(
        to_user="gh_demo",
        from_user="openid_user",
        create_time=0,
        msg_type=msg_type,
        content=content,
        event=event,
    )


def test_help() -> None:
    assert "可用指令" in (reply_for(_message("text", "帮助")) or "")


def test_time() -> None:
    assert "Asia/Shanghai" in (reply_for(_message("text", "时间")) or "")


def test_remind() -> None:
    assert "收到提醒请求" in (reply_for(_message("text", "提醒我 明天开会")) or "")


def test_subscribe() -> None:
    assert "MailKit 小满" in (reply_for(_message("event", event="subscribe")) or "")


def test_echo() -> None:
    assert "收到：随便聊聊" in (reply_for(_message("text", "随便聊聊")) or "")


def test_voice() -> None:
    assert "收到语音" in (reply_for(_message("voice")) or "")
