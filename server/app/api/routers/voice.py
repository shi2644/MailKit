"""小程序语音转文字。"""

from __future__ import annotations

from fastapi import APIRouter, Depends, File, Form, UploadFile
from shared.db.models import User

from app.api.deps import get_current_user
from app.schemas.voice import VoiceTextResponse
from app.services import voice_service

router = APIRouter(prefix="/voice", tags=["voice"])


@router.post("/transcribe", response_model=VoiceTextResponse)
async def transcribe_voice(
    file: UploadFile = File(...),
    voice_format: str = Form(default="mp3"),
    _user: User = Depends(get_current_user),
) -> VoiceTextResponse:
    """小程序录音上传后转文字；上限 3MB。"""
    audio = await file.read()
    text = await voice_service.transcribe(audio, voice_format)
    return VoiceTextResponse(text=text)
