"""语音转写接口边界测试（不调用腾讯云）。"""

from __future__ import annotations

import base64

from pydantic import SecretStr

from app.core.config import settings

INTERNAL_HEADERS = {"X-Internal-Token": "internal-token"}


def test_internal_voice_rejects_bad_base64(api, monkeypatch) -> None:
    client, _ = api
    monkeypatch.setattr(settings, "internal_api_token", SecretStr("internal-token"))
    response = client.post(
        "/internal/voice/transcribe",
        json={"audio_base64": "not-base64", "voice_format": "mp3"},
        headers=INTERNAL_HEADERS,
    )
    assert response.status_code == 400


def test_internal_voice_requires_asr_config(api, monkeypatch) -> None:
    client, _ = api
    monkeypatch.setattr(settings, "internal_api_token", SecretStr("internal-token"))
    monkeypatch.setattr(settings, "tencent_asr_secret_id", SecretStr(""))
    monkeypatch.setattr(settings, "tencent_asr_secret_key", SecretStr(""))
    response = client.post(
        "/internal/voice/transcribe",
        json={
            "audio_base64": base64.b64encode(b"fake-mp3").decode(),
            "voice_format": "mp3",
        },
        headers=INTERNAL_HEADERS,
    )
    assert response.status_code == 503
    assert "语音识别未配置" in response.json()["detail"]
