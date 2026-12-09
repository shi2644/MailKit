"""服务间接口结构：wechat_demo → 主项目 agent。"""

from __future__ import annotations

from pydantic import BaseModel, Field, model_validator

from app.schemas.chat import ChatCommandResponse


class InternalChatRequest(BaseModel):
    """服务号适配器提交的一条用户消息。"""

    #: 绑定开放平台时有值；绑定码方案下可以为空。
    unionid: str | None = Field(default=None, max_length=64)
    #: 服务号 openid；绑定码方案的主键。
    mp_openid: str | None = Field(default=None, max_length=128)
    text: str = Field(min_length=1, max_length=2000)
    confirm: bool = False
    client_now: str | None = Field(default=None, max_length=40)
    timezone_offset_minutes: int | None = Field(default=None, ge=-840, le=840)

    @model_validator(mode="after")
    def _require_identity(self) -> InternalChatRequest:
        if not self.unionid and not self.mp_openid:
            raise ValueError("unionid 或 mp_openid 至少提供一个")
        return self


class InternalChatResponse(ChatCommandResponse):
    """agent 回复，附带用户归属信息。"""

    user_id: str
    created: bool
    #: 仅在没有 mp_openid、无法创建访客账号时为 True。
    needs_binding: bool = False
    bind_code: str | None = None


class InternalBindCodeRequest(BaseModel):
    """服务号 openid 生成绑定码。"""

    mp_openid: str = Field(min_length=1, max_length=128)


class InternalBindCodeResponse(BaseModel):
    """绑定码与有效期（秒）。"""

    code: str
    expires_in: int


class InternalWeChatUnbindRequest(BaseModel):
    """服务号解除绑定请求。"""

    mp_openid: str = Field(min_length=1, max_length=128)


class InternalWeChatUnbindResponse(BaseModel):
    """解绑结果；unbound=False 表示该服务号本来就没有绑定。"""

    unbound: bool
    message: str


class InternalFailureRequest(BaseModel):
    """服务号适配器上报一次助手异常。"""

    unionid: str | None = Field(default=None, max_length=64)
    mp_openid: str | None = Field(default=None, max_length=128)
    text: str = Field(default="", max_length=2000)
    stage: str = Field(default="wechat_api", max_length=30)
    reason: str = Field(default="unknown", max_length=500)

    @model_validator(mode="after")
    def _require_identity(self) -> InternalFailureRequest:
        if not self.unionid and not self.mp_openid:
            raise ValueError("unionid 或 mp_openid 至少提供一个")
        return self


class InternalFailureResponse(BaseModel):
    """异常上报结果。"""

    recorded: bool


class InternalSimulationRequest(BaseModel):
    """后台模拟测试邮件发送请求。"""

    target_email: str = Field(min_length=3, max_length=254)
    kind: str = Field(default="custom", max_length=30)
    subject: str = Field(default="", max_length=180)
    body: str = Field(default="", max_length=5000)
    created_by: str = Field(default="", max_length=254)


class InternalSimulationResponse(BaseModel):
    """模拟邮件发送结果。"""

    id: str
    status: str
    subject: str
    error: str | None = None
