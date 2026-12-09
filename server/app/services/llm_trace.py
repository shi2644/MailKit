"""一轮对话内的模型调用记录：提示词、输出与耗时。

只在一轮请求内生效（ContextVar），模型网关调用前后记录；未开启记录时
为无操作，因此后台脚本、单独的解析接口不会留下轨迹。
仅用于管理后台排查，不写入日志。
"""

from __future__ import annotations

from contextvars import ContextVar, Token
from typing import Any

MAX_CALLS = 20
MAX_MESSAGE_CHARS = 20000
MAX_RESPONSE_CHARS = 8000

_current: ContextVar[list[dict[str, Any]] | None] = ContextVar(
    "llm_calls", default=None
)

#: 系统提示词特征 → 调用用途；未命中时取提示词开头作为名称。
_PURPOSE_MARKERS: tuple[tuple[str, str], ...] = (
    ("MailKit 的调度器", "意图路由"),
    ("用户画像抽取器", "画像抽取"),
    ("对话记忆压缩器", "会话摘要"),
    ("日程 JSON 抽取器", "日程解析"),
    ("邮件检索关键词扩展器", "邮件检索"),
    ("归档简报助手", "归档简报"),
    ("长计划助手的槽位抽取器", "计划信息抽取"),
    ("长计划拆解器", "计划生成"),
    ("MailKit 邮件助手", "闲聊回复"),
)


def start() -> Token[list[dict[str, Any]] | None]:
    """开始记录一轮请求内的模型调用。"""
    return _current.set([])


def reset(token: Token[list[dict[str, Any]] | None]) -> None:
    """结束记录，恢复上一个上下文。"""
    _current.reset(token)


def collect() -> list[dict[str, Any]]:
    """返回本轮已记录的调用（副本）。"""
    return list(_current.get() or [])


def purpose_for(messages: list[dict[str, str]]) -> str:
    """根据系统提示词判断本次调用用途。"""
    system = next(
        (
            str(message.get("content") or "")
            for message in messages
            if message.get("role") == "system"
        ),
        "",
    )
    for marker, label in _PURPOSE_MARKERS:
        if marker in system:
            return label
    text = system.strip().splitlines()[0] if system.strip() else ""
    return text[:24] or "模型调用"


def record(
    *,
    messages: list[dict[str, str]],
    response: str | None,
    latency_ms: int,
    model: str,
    error: str | None = None,
) -> None:
    """记录一次模型调用；未开启或超出上限时忽略。"""
    calls = _current.get()
    if calls is None or len(calls) >= MAX_CALLS:
        return
    calls.append(
        {
            "seq": len(calls) + 1,
            "purpose": purpose_for(messages),
            "model": model,
            "messages": [
                {
                    "role": str(message.get("role") or ""),
                    "content": str(message.get("content") or "")[
                        :MAX_MESSAGE_CHARS
                    ],
                }
                for message in messages
            ],
            "response": (response or "")[:MAX_RESPONSE_CHARS] or None,
            "error": error,
            "latency_ms": max(0, latency_ms),
        }
    )
