"""语音转文字请求/响应。"""

from __future__ import annotations

from pydantic import BaseModel, Field


class VoiceTextResponse(BaseModel):
    """识别出的文字。"""

    text: str


class InternalVoiceRequest(BaseModel):
    """服务号适配器提交的语音（base64）。"""

    audio_base64: str = Field(min_length=1)
    voice_format: str = Field(default="mp3", max_length=20)
