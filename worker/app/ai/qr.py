"""二维码图片解码。

把邮件图片附件、内嵌 cid 图片和 HTML data URI 图片中的二维码解码为
http(s) 链接，供 AI 研判写入 `key_points[].links`（description=二维码链接）。
只保留链接，不记录图片内容或解码原文。
"""

from __future__ import annotations

import base64
import logging
import re
from io import BytesIO

import zxingcpp
from PIL import Image

logger = logging.getLogger(__name__)

MAX_IMAGES = 20
MAX_IMAGE_BYTES = 8 * 1024 * 1024
MAX_PIXELS = 25_000_000
_DATA_URI_RE = re.compile(
    r"data:image/[^;,\"']+;base64,([A-Za-z0-9+/=\s]+)", re.IGNORECASE
)

#: 防止解压炸弹；超过阈值时 Pillow 会抛异常，由调用方忽略。
Image.MAX_IMAGE_PIXELS = MAX_PIXELS


def _decode_image(data: bytes) -> list[str]:
    """解码单张图片中的二维码链接。"""
    if not data or len(data) > MAX_IMAGE_BYTES:
        return []
    try:
        with Image.open(BytesIO(data)) as image:
            results = zxingcpp.read_barcodes(image.convert("RGB"))
    except Exception:  # noqa: BLE001 - 损坏图片/超大图片不影响研判
        return []

    links: list[str] = []
    for result in results:
        text = str(getattr(result, "text", "") or "").strip()
        if text.startswith(("http://", "https://")) and text not in links:
            links.append(text)
    return links


def decode_qr_links(images: list[bytes], body_html: str = "") -> list[str]:
    """从图片字节与 HTML data URI 中解码二维码链接。

    Args:
        images: 图片附件内容（含 cid 内嵌图片）。
        body_html: 邮件 HTML 正文，用于补扫 data URI 图片。

    Returns:
        去重后的 http(s) 链接列表。
    """
    links: list[str] = []
    scanned = 0

    for data in images:
        if scanned >= MAX_IMAGES:
            break
        scanned += 1
        for link in _decode_image(data):
            if link not in links:
                links.append(link)

    for match in _DATA_URI_RE.finditer(body_html or ""):
        if scanned >= MAX_IMAGES:
            break
        try:
            raw = re.sub(r"\s+", "", match.group(1))
            data = base64.b64decode(raw, validate=False)
        except (ValueError, TypeError):
            continue
        scanned += 1
        for link in _decode_image(data):
            if link not in links:
                links.append(link)

    if links:
        logger.info("qr_links_decoded", extra={"count": len(links)})
    return links
