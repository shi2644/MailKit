"""工具类接口：二维码生成等。

二维码用于邮件内链接的平台兜底（小程序无法直接唤起外部浏览器时，
用户扫码在手机上打开）。仅登录用户可用，文本长度受限。
"""

from __future__ import annotations

import io

import segno
from fastapi import APIRouter, Depends, Query
from fastapi.responses import Response
from shared.db.models import User

from app.api.deps import get_current_user

router = APIRouter(prefix="/tools", tags=["tools"])

#: 二维码内容长度上限；链接足够用，同时避免接口被当作文本编码器滥用。
QR_TEXT_MAX_LENGTH = 512

#: 二维码图片边长上限；超出时按比例缩小。
QR_IMAGE_MAX_SIZE = 640


@router.get("/qrcode")
async def generate_qrcode(
    text: str = Query(default=..., max_length=QR_TEXT_MAX_LENGTH),
    user: User = Depends(get_current_user),
) -> Response:
    """把文本（通常是链接）生成 PNG 二维码，供扫码打开。"""
    qr = segno.make(text, error="m")
    scale = min(QR_IMAGE_MAX_SIZE // (qr.symbol_size()[0] + 8), 16)
    buffer = io.BytesIO()
    qr.save(buffer, kind="png", scale=max(scale, 2))
    return Response(
        content=buffer.getvalue(),
        media_type="image/png",
        headers={"Cache-Control": "no-store"},
    )
