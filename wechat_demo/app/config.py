"""Demo 配置：只读环境变量，不依赖主项目。"""

from __future__ import annotations

import logging
import os
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path

from dotenv import load_dotenv

# 固定读取本目录的 .env，避免从不同工作目录启动时读不到。
# 容器里可能由 docker --env-file 注入、且 .env 对运行用户不可读，忽略即可。
try:
    load_dotenv(Path(__file__).resolve().parents[1] / ".env")
except OSError:
    pass

logger = logging.getLogger(__name__)

DEFAULT_TOKEN = "demotoken"


@dataclass(frozen=True)
class Settings:
    """服务号 demo 需要的配置。"""

    token: str
    app_id: str = ""
    app_secret: str = ""
    #: 服务号 AppID/AppSecret，用于 user/info 取 UnionID 和发客服消息。
    mp_app_id: str = ""
    mp_app_secret: str = ""
    #: 主项目内部聊天接口，例如 http://172.17.0.1:8000/internal/chat/command
    chat_api_url: str = ""
    internal_api_token: str = ""
    #: 服务号模板消息 ID；用于提醒/早晚报主动推送。
    template_id: str = ""

    @property
    def agent_enabled(self) -> bool:
        """四项都配好时才接管文本消息。"""
        return bool(
            self.mp_app_id
            and self.mp_app_secret
            and self.chat_api_url
            and self.internal_api_token
        )

    @property
    def bind_api_url(self) -> str:
        """由聊天接口地址推导绑定码接口地址。"""
        marker = "/chat/command"
        if marker not in self.chat_api_url:
            return ""
        return self.chat_api_url.rsplit(marker, 1)[0] + "/wechat/bind-code"

    @property
    def voice_api_url(self) -> str:
        """由聊天接口地址推导语音转写接口地址。"""
        marker = "/chat/command"
        if marker not in self.chat_api_url:
            return ""
        return self.chat_api_url.rsplit(marker, 1)[0] + "/voice/transcribe"

    @property
    def unbind_api_url(self) -> str:
        """由聊天接口地址推导解绑接口地址。"""
        marker = "/chat/command"
        if marker not in self.chat_api_url:
            return ""
        return self.chat_api_url.rsplit(marker, 1)[0] + "/wechat/unbind"

    @property
    def failure_api_url(self) -> str:
        """由聊天接口地址推导异常上报接口地址。"""
        marker = "/chat/command"
        if marker not in self.chat_api_url:
            return ""
        return self.chat_api_url.rsplit(marker, 1)[0] + "/chat/failure"

    @property
    def reminder_due_url(self) -> str:
        """由聊天接口地址推导到期提醒地址。"""
        marker = "/chat/command"
        if marker not in self.chat_api_url:
            return ""
        return self.chat_api_url.rsplit(marker, 1)[0] + "/reminders/due"

    @property
    def reminders_enabled(self) -> bool:
        """有 agent 配置即可轮询；模板缺失时由客服消息兜底。"""
        return self.agent_enabled


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    """从环境变量读取配置；Token 缺失时用 demo 值并告警。"""
    token = os.getenv("WECHAT_TOKEN", "").strip() or DEFAULT_TOKEN
    if token == DEFAULT_TOKEN:
        logger.warning(
            "WECHAT_TOKEN 未设置，正在使用 %s；上线前务必更换", DEFAULT_TOKEN
        )
    return Settings(
        token=token,
        app_id=os.getenv("WECHAT_APP_ID", "").strip(),
        app_secret=os.getenv("WECHAT_APP_SECRET", "").strip(),
        mp_app_id=os.getenv("WECHAT_MP_APP_ID", "").strip(),
        mp_app_secret=os.getenv("WECHAT_MP_APP_SECRET", "").strip(),
        chat_api_url=os.getenv("CHAT_API_URL", "").strip(),
        internal_api_token=os.getenv("INTERNAL_API_TOKEN", "").strip(),
        template_id=os.getenv("WECHAT_TEMPLATE_ID", "").strip(),
    )
