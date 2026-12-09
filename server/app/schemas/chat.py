"""聊天助手（自然语言 CRUD）的请求/响应结构。"""

from __future__ import annotations

from datetime import datetime

from pydantic import BaseModel, Field


class ChatCommandRequest(BaseModel):
    """用户输入的自然语言指令。"""

    text: str = Field(min_length=1, max_length=500)
    #: 破坏性操作二次确认：true 时直接执行（客户端已列明影响对象）。
    confirm: bool = False
    #: 会话 ID；为空时服务端复用最近 24 小时内的会话或新建。
    session_id: str | None = Field(default=None, max_length=36)
    #: 客户端当前时间（ISO8601，UTC 或带偏移）；用于解析“明天”等相对时间。
    client_now: str | None = Field(default=None, max_length=40)
    #: 客户端时区偏移（JS getTimezoneOffset，UTC 减本地，分钟）。
    timezone_offset_minutes: int | None = Field(default=None, ge=-840, le=840)


class ChatTarget(BaseModel):
    """一条受影响的对象（邮件或日程）。"""

    type: str  # email / schedule
    id: str
    title: str


class ChatCommandResponse(BaseModel):
    """执行结果。

    - 破坏性操作（如删除日程）首次返回 needs_confirmation=True 与
      targets 列表，不执行；客户端确认后带 confirm=true 重发。
    - 其余操作直接执行，targets 为实际影响对象。
    """

    intent: str
    #: 编排器路由出的任务：profile / email / calendar / recommend / chat。
    task: str | None = None
    message: str
    needs_confirmation: bool = False
    targets: list[ChatTarget] = Field(default_factory=list)
    affected: int = 0
    #: 本次对话所属会话；客户端后续请求带回，服务端据此加载上下文。
    session_id: str | None = None


class ChatHistoryMessage(BaseModel):
    """历史消息；只含对话文本与对象引用，不含邮件正文。"""

    role: str
    text: str
    targets: list[ChatTarget] = Field(default_factory=list)
    created_at: datetime


class ChatHistoryResponse(BaseModel):
    """最近会话的历史消息。"""

    session_id: str | None = None
    messages: list[ChatHistoryMessage] = Field(default_factory=list)
