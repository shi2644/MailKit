"""二维码解码测试：生成一张 QR 图片，解码出其中的链接。"""

from io import BytesIO

import qrcode
from worker.app.ai.qr import decode_qr_links


def test_decode_qr_link() -> None:
    """二维码中的 http(s) 链接应被识别并去重。"""
    image = qrcode.make("https://example.com/join")
    buffer = BytesIO()
    image.save(buffer, format="PNG")

    links = decode_qr_links([buffer.getvalue()])

    assert links == ["https://example.com/join"]


def test_decode_qr_ignores_non_url_text() -> None:
    """二维码内容不是 http(s) 链接时忽略。"""
    image = qrcode.make("WIFI:S:test;T:WPA;P:secret;;")
    buffer = BytesIO()
    image.save(buffer, format="PNG")

    assert decode_qr_links([buffer.getvalue()]) == []
